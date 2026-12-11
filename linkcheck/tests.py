"""Tests for the weekly link checker. No test touches the network: `responses`
intercepts every request and refuses any address a test hasn't registered."""
import io
import threading
import time
from datetime import timedelta
from unittest import mock

import requests
import responses
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from urllib3.exceptions import MaxRetryError, NameResolutionError, NewConnectionError

from linkcheck import checker, runner
from linkcheck.checker import Config, check_urls, group_by_host, normalise
from linkcheck.models import LinkCheck, LinkCheckRun
from resources.models import ResourceCategory, ResourceItem
from tools.models import Tool, ToolCategory

PAGE = "https://tool.example.org/app"
HTML = "text/html; charset=utf-8"


def connection_error(reason):
    """A ConnectionError wrapped the way requests wraps urllib3's."""
    return requests.ConnectionError(MaxRetryError(None, PAGE, reason))


class MockedHTTP:
    def setUp(self):
        super().setUp()
        self.http = responses.RequestsMock(assert_all_requests_are_fired=False)
        self.http.start()
        self.addCleanup(self.http.stop, allow_assert=False)
        self.addCleanup(self.http.reset)

    def page(self, url=PAGE, status=200, head=None, body="<title>A tool</title>", **kwargs):
        """Register HEAD and GET for `url`. HEAD's status is `head` if given."""
        self.http.add("HEAD", url, status=head or status, content_type=HTML, **kwargs)
        self.http.add("GET", url, status=status, body=body, content_type=HTML, **kwargs)

    def redirect(self, url, to, status=301):
        self.page(url, status=status, headers={"Location": to}, body="")

    def request_error(self, error, url=PAGE):
        self.http.add("HEAD", url, body=error)
        self.http.add("GET", url, body=error)

    def check(self, url=PAGE):
        return check_urls([url], Config.from_settings())[url]

    def methods(self):
        return [call.request.method for call in self.http.calls]

    def assertResult(self, outcome, result, reason=None):
        self.assertEqual(outcome.result, result, outcome)
        if reason:
            self.assertIn(reason, outcome.reason)


class ResultRuleTests(MockedHTTP, SimpleTestCase):
    def test_every_status_rule(self):
        rules = {
            "works": [200, 204, 299],
            "broken": [404, 410, 500, 501, 502, 503, 504, 599],
            "unsure": [401, 403, 429, 400, 402, 451, 304],
        }
        for result, statuses in rules.items():
            for status in statuses:
                with self.subTest(status=status):
                    self.http.reset()
                    self.page(status=status)
                    outcome = self.check()
                    self.assertResult(outcome, result)
                    self.assertEqual(outcome.status_code, status)

    def test_connection_failures(self):
        cases = [
            (requests.ConnectTimeout("slow"), "broken", "timeout"),
            (requests.ReadTimeout("slow"), "broken", "timeout"),
            (connection_error(NameResolutionError("tool.example.org", None, OSError("no such host"))),
             "broken", "unknown domain"),
            (connection_error(NewConnectionError(None, "[Errno 111] Connection refused")),
             "broken", "connection refused"),
            (requests.exceptions.SSLError("handshake failure"), "broken", "SSL/certificate error"),
            (requests.exceptions.SSLError(
                "SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: "
                "certificate has expired (_ssl.c:1016)')"), "broken", "(certificate has expired)"),
            (requests.exceptions.SSLError(
                "SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: "
                "unable to get local issuer certificate (_ssl.c:1016)')"), "unsure", "browsers may accept it"),
            (requests.ConnectionError("Connection reset by peer"), "unsure", "ConnectionError"),
            (requests.ConnectionError(), "unsure", "ConnectionError"),
            (requests.exceptions.InvalidURL("bad redirect"), "unsure", "InvalidURL"),
        ]
        for error, result, reason in cases:
            with self.subTest(error=error):
                self.http.reset()
                self.request_error(error)
                outcome = self.check()
                self.assertResult(outcome, result, reason)
                self.assertIsNone(outcome.status_code)

    def test_follows_up_to_five_redirects(self):
        for hops, result in [(5, "works"), (6, "unsure")]:
            with self.subTest(hops=hops):
                self.http.reset()
                for n in range(hops):
                    self.redirect(f"https://tool.example.org/{n}", f"https://tool.example.org/{n + 1}", status=302)
                self.page(f"https://tool.example.org/{hops}")
                self.assertResult(self.check("https://tool.example.org/0"), result)

    def test_page_title_that_says_not_found(self):
        for title in ["404", "Page Not Found", "Error: NOT FOUND | Site", "page\n not   found", "Not&nbsp;Found"]:
            with self.subTest(title=title):
                self.http.reset()
                self.page(body=f"<html><head><TITLE lang=en>{title}</TITLE></head></html>")
                outcome = self.check()
                self.assertResult(outcome, "unsure", "title")
                self.assertEqual(outcome.status_code, 200)

    def test_not_found_outside_the_title_is_ignored(self):
        self.page(body="<title>Gene search</title><p>404 not found</p>")
        self.assertResult(self.check(), "works")

    def test_bad_encoding_and_nul_characters_do_not_break_the_title(self):
        self.http.add("HEAD", PAGE, content_type="text/html; charset=nonsense")
        self.http.add("GET", PAGE, body=b"<title>Not\x00 found \xff</title>", content_type="text/html; charset=nonsense")
        outcome = self.check()
        self.assertResult(outcome, "unsure")
        self.assertNotIn("\x00", outcome.reason)

    def test_deep_link_that_ends_on_a_home_page(self):
        for home in ["https://tool.example.org/", "https://other.example.net/"]:
            with self.subTest(home=home):
                self.http.reset()
                self.redirect(PAGE, home)
                self.page(home)
                self.assertResult(self.check(), "unsure", "home page")

    def test_home_page_link_itself_works(self):
        for url in ["https://tool.example.org/", "https://tool.example.org"]:
            self.page(url)
            self.assertResult(self.check(url), "works")

    def test_moved_needs_a_permanent_redirect_to_another_site(self):
        new = "https://new.example.net/app"
        cases = [
            (301, new, "moved"), (308, new, "moved"), (302, new, "works"), (307, new, "works"),
            (301, "https://tool.example.org/v2", "works"), (301, "https://www.tool.example.org/app", "works"),
        ]
        for status, target, result in cases:
            with self.subTest(status=status, target=target):
                self.http.reset()
                self.redirect(PAGE, target, status=status)
                self.page(target)
                outcome = self.check()
                self.assertResult(outcome, result)
                self.assertEqual(outcome.final_url, target)

    def test_moved_to_a_dead_page_is_broken(self):
        self.redirect(PAGE, "https://new.example.net/app")
        self.page("https://new.example.net/app", status=404)
        self.assertResult(self.check(), "broken", "404")


class RequestTests(MockedHTTP, SimpleTestCase):
    def test_get_decides_when_head_is_rejected(self):
        for head in [403, 404, 405, 501, 500, 503]:
            with self.subTest(head=head):
                self.http.reset()
                self.page(head=head)
                outcome = self.check()
                self.assertResult(outcome, "works")
                self.assertEqual((outcome.method, outcome.status_code, outcome.attempts), ("GET", 200, 1))

    def test_get_decides_when_head_fails(self):
        self.http.add("HEAD", PAGE, body=requests.ReadTimeout("slow"))
        self.http.add("GET", PAGE, body="<title>Fine</title>", content_type=HTML)
        self.assertResult(self.check(), "works")

    def test_files_need_only_head(self):
        self.http.add("HEAD", PAGE, content_type="application/pdf")
        self.assertEqual(self.check().method, "HEAD")
        self.assertEqual(self.methods(), ["HEAD"])

    def test_rate_limited_site_is_not_asked_again(self):
        self.page(status=429)
        self.check()
        self.assertEqual(self.methods(), ["HEAD"])

    def test_reads_at_most_64_kb(self):
        read = []

        class Response:
            encoding = "utf-8"

            def iter_content(self, size):
                for _ in range(1000):
                    read.append(size)
                    yield b"x" * size

        self.assertEqual(checker.read_title(Response(), 20), "")
        self.assertEqual(sum(read), 64 * 1024)

    def test_title_beyond_64_kb_is_not_seen(self):
        self.page(body=" " * 70_000 + "<title>404</title>")
        self.assertResult(self.check(), "works")

    def test_a_slow_body_is_cut_off(self):
        class Response:
            encoding = "utf-8"

            def iter_content(self, size):
                yield b"<title>Fine</title>"
                yield from iter(lambda: b"x", None)  # would never end

        self.assertEqual(checker.read_title(Response(), 0), "Fine")

    def test_user_agent_and_timeouts(self):
        self.page()
        with mock.patch.object(requests.Session, "request", autospec=True, side_effect=requests.Session.request) as sent:
            self.check()
        self.assertEqual(sent.call_args.kwargs["timeout"], (10, 20))
        agent = self.http.calls[0].request.headers["User-Agent"]
        self.assertEqual(agent, f"AMRxHub-LinkChecker/1.0 (+https://amrxhub.helixbiogeninstitute.org{reverse('about')})")

    def test_temporary_failure_recovers_on_the_second_pass(self):
        for method in ("HEAD", "GET"):
            self.http.add(method, PAGE, status=503)
            self.http.add(method, PAGE, status=200, body="", content_type=HTML)
        outcome = self.check()
        self.assertResult(outcome, "works")
        self.assertEqual(outcome.attempts, 2)

    def test_only_broken_links_are_tried_again_after_the_wait(self):
        good, blocked = "https://a.example.org/", "https://b.example.org/"
        self.page(good)
        self.page(blocked, status=403)
        self.page(status=404)
        config = Config("test", 1, 1, 4, 0, 60)
        with mock.patch.object(threading.Event, "wait", autospec=True, return_value=False) as wait:
            results = check_urls([good, blocked, PAGE], config)
        self.assertIn(mock.call(mock.ANY, 60), wait.call_args_list)
        self.assertEqual([results[u].attempts for u in (good, blocked, PAGE)], [1, 1, 2])
        self.assertResult(results[PAGE], "broken", "404")


class HostTests(MockedHTTP, SimpleTestCase):
    def test_one_group_per_host(self):
        urls = [
            "https://www.who.int/a", "https://pubmlst.org/x", "http://WHO.int:8080/b", "https://who.int/c",
            "https://rest.pubmlst.org/y",
        ]
        groups = group_by_host(urls)
        self.assertEqual(groups, [[urls[0], urls[2], urls[3]], [urls[1]], [urls[4]]])

    def test_one_site_is_never_checked_in_parallel_but_sites_are(self):
        active, most_sites, clashes, lock = set(), [0], [], threading.Lock()

        def slow_check(session, url, config, log):
            host = checker.site(url)
            with lock:
                if host in active:
                    clashes.append(url)
                active.add(host)
                most_sites[0] = max(most_sites[0], len(active))
            time.sleep(0.02)
            with lock:
                active.discard(host)
            return checker.Outcome("works", "200")

        urls = [f"https://site{s}.example.org/{n}" for n in range(4) for s in range(3)]
        with mock.patch.object(checker, "check_url", slow_check):
            self.assertEqual(len(check_urls(urls, Config.from_settings())), 12)
        self.assertEqual(clashes, [])
        self.assertGreater(most_sites[0], 1)

    def test_pauses_between_links_on_one_site(self):
        urls = [f"https://tool.example.org/{n}" for n in range(3)]
        for url in urls:
            self.page(url)
        started = time.monotonic()
        check_urls(urls, Config("test", 1, 1, 4, 0.05, 0))
        self.assertGreaterEqual(time.monotonic() - started, 0.1)

    def test_a_crash_is_raised_and_leaves_no_threads(self):
        urls = [f"https://site{s}.example.org/{n}" for s in range(6) for n in range(2)]
        with mock.patch.object(checker, "check_url", side_effect=[RuntimeError("bug")] + [checker.Outcome("works", "")] * 20):
            started = time.monotonic()
            with self.assertRaisesMessage(RuntimeError, "bug"):
                check_urls(urls, Config("test", 1, 1, 2, 30, 0))  # would pause for 30 seconds
            self.assertLess(time.monotonic() - started, 5)
        self.assertEqual([t.name for t in threading.enumerate() if t.name.startswith("link-check")], [])

    def test_normalise(self):
        self.assertEqual(normalise("  https://a.org/x?y=1#part \n"), "https://a.org/x?y=1")
        self.assertEqual(normalise(None), "")


class CatalogueTestCase(MockedHTTP, TestCase):
    def setUp(self):
        super().setUp()
        self.category = ToolCategory.objects.create(name="General", description="d")
        self.resource_category = ResourceCategory.objects.create(name="Guides", icon="fas fa-book")

    def tool(self, name="Tool", url=PAGE, **fields):
        return Tool.objects.create(
            name=name, category=self.category, description="d", short_description="s", url=url, **fields)

    def resource(self, title="Guide", link=PAGE, **fields):
        return ResourceItem.objects.create(
            title=title, category=self.resource_category, description="d", link=link, **fields)

    def run_command(self, *args):
        out = io.StringIO()
        call_command("check_links", *args, stdout=out)
        return out.getvalue()


class CommandTests(CatalogueTestCase):
    def test_a_full_run(self):
        self.page()
        self.page("https://gone.example.org/x", status=404)
        tool, gone = self.tool(), self.tool("Gone", "https://gone.example.org/x")
        updated_at = tool.updated_at
        output = self.run_command("--trigger", "schedule")

        run = LinkCheckRun.objects.get()
        self.assertEqual((run.status, run.trigger), ("completed", "schedule"))
        self.assertEqual((run.works_count, run.broken_count), (1, 1))
        self.assertIsNotNone(run.finished_at)
        self.assertIn("1 works, 1 broken", output)
        check = LinkCheck.objects.get(tool=gone)
        self.assertEqual((check.result, check.status_code, check.method, check.attempts), ("broken", 404, "GET", 2))
        tool.refresh_from_db(), gone.refresh_from_db()
        self.assertIsNotNone(tool.link_checked_at)
        self.assertEqual(tool.updated_at, updated_at)  # public in the API; only people change it
        self.assertEqual((gone.link_fail_count, gone.approval_status), (1, "approved"))

    def test_shared_link_is_requested_once_and_saved_for_each_record(self):
        self.page()
        self.tool("One"), self.tool("Two", f" {PAGE}#top"), self.resource()
        self.run_command()
        self.assertEqual(self.methods(), ["HEAD", "GET"])
        self.assertEqual(LinkCheck.objects.filter(url=PAGE, result="works").count(), 3)
        self.assertEqual(LinkCheck.objects.filter(resource__isnull=False).count(), 1)

    def test_links_that_cannot_be_requested(self):
        ftp = self.tool("FTP", "ftp://example.org/data")
        self.resource("PDF only", "", pdf_file="resources/pdfs/a.pdf")
        self.resource("Mail", "mailto:a@example.org")
        self.resource("Invalid", "https://[broken")
        self.resource("No host", "https:///path")
        self.run_command()
        self.assertEqual(len(self.http.calls), 0)
        self.assertEqual(LinkCheck.objects.filter(result="not_checked", attempts=0).count(), 5)
        self.assertEqual(LinkCheckRun.objects.get().not_checked_count, 5)
        ftp.refresh_from_db()
        self.assertIsNone(ftp.link_checked_at)

    def test_which_records_are_checked(self):
        self.page()
        self.tool("Approved")
        self.tool("Pending", approval_status="pending")
        self.tool("Rejected", approval_status="rejected")
        self.tool("Inactive", is_active=False)
        self.tool("Flagged", approval_status="pending", link_auto_flagged=True)
        self.run_command()
        self.assertEqual(
            set(LinkCheck.objects.values_list("tool__name", flat=True)), {"Approved", "Flagged"})

    def test_limit_counts_distinct_urls(self):
        for n in range(3):
            self.page(f"https://site{n}.example.org/")
            self.tool(f"A{n}", f"https://site{n}.example.org/")
            self.tool(f"B{n}", f"https://site{n}.example.org/")
        self.run_command("--limit", "2")
        self.assertEqual(LinkCheck.objects.count(), 4)
        with self.assertRaises(CommandError):
            self.run_command("--limit", "0")

    def test_dry_run_writes_nothing(self):
        self.page()
        tool = self.tool()
        output = self.run_command("--dry-run")
        self.assertIn(f"tool {tool.pk}  {PAGE}", output)
        self.assertIn("nothing saved", output)
        self.assertFalse(LinkCheckRun.objects.exists() or LinkCheck.objects.exists())
        tool.refresh_from_db()
        self.assertIsNone(tool.link_checked_at)

    def test_one_url_prints_each_step_and_writes_nothing(self):
        self.redirect(PAGE, "https://new.example.net/app")
        self.page("https://new.example.net/app")
        output = self.run_command("--url", f" {PAGE}#x")
        for text in [f"301 redirect from {PAGE}", "HEAD https://new", "GET https://new", "A tool", "Result: moved"]:
            self.assertIn(text, output)
        self.assertIn("not_checked", self.run_command("--url", "ftp://example.org/"))
        self.assertFalse(LinkCheckRun.objects.exists() or LinkCheck.objects.exists())

    def test_overlapping_run_is_refused(self):
        LinkCheckRun.objects.create(started_at=timezone.now() - timedelta(hours=2))
        for args in [[], ["--dry-run"]]:
            with self.assertRaisesMessage(CommandError, "still running"):
                self.run_command(*args)
        self.assertEqual(LinkCheckRun.objects.count(), 1)

    def test_dead_run_is_marked_failed_and_does_not_block(self):
        dead = LinkCheckRun.objects.create(started_at=timezone.now() - timedelta(hours=4))
        self.run_command()
        dead.refresh_from_db()
        self.assertEqual(dead.status, "failed")
        self.assertEqual(LinkCheckRun.objects.filter(status="completed").count(), 1)

    def test_database_allows_only_one_running_run(self):
        LinkCheckRun.objects.create(started_at=timezone.now())
        with mock.patch.object(runner, "refuse_if_running"), self.assertRaises(runner.RunInProgress):
            # As if both runs had passed the check in the same moment
            with mock.patch.object(LinkCheckRun.objects, "filter"):
                runner.start_run("manual")

    def test_crash_marks_the_run_failed_and_is_raised(self):
        self.tool()
        with mock.patch.object(checker, "check_url", side_effect=RuntimeError("bug")):
            with self.assertRaisesMessage(RuntimeError, "bug"):
                self.run_command()
        run = LinkCheckRun.objects.get()
        self.assertEqual((run.status, run.abort_reason), ("failed", "RuntimeError: bug"))

    def test_record_deleted_during_the_run(self):
        self.page()
        self.tool("Kept")
        targets = runner.find_targets() + [runner.Target("tool", 999999, PAGE)]
        with mock.patch.object(runner, "find_targets", return_value=targets):
            self.run_command()
        self.assertEqual(LinkCheckRun.objects.get().works_count, 1)

    @override_settings(LINK_CHECK_RETENTION_DAYS=30)
    def test_old_results_are_deleted(self):
        tool = self.tool(url="ftp://example.org/")
        run = LinkCheckRun.objects.create(started_at=timezone.now(), status="completed")
        for days in (31, 29):
            LinkCheck.objects.create(
                run=run, tool=tool, result="works", checked_at=timezone.now() - timedelta(days=days))
        self.assertIn("Deleted 1 old results", self.run_command())
        self.assertEqual(LinkCheck.objects.filter(run=run).count(), 1)

    def test_a_check_belongs_to_exactly_one_record(self):
        run = LinkCheckRun.objects.create(started_at=timezone.now(), status="completed")
        tool, resource = self.tool(), self.resource()
        for records in [{}, {"tool": tool, "resource": resource}]:
            with self.assertRaises(IntegrityError), transaction.atomic():
                LinkCheck.objects.create(run=run, result="works", checked_at=timezone.now(), **records)


class AdminTests(CatalogueTestCase):
    def setUp(self):
        super().setUp()
        User = get_user_model()
        self.client.force_login(
            User.objects.create_superuser(email="admin@example.com", password="pw-12345678"),
            backend="django.contrib.auth.backends.ModelBackend")
        self.page()
        self.record, self.item = self.tool(), self.resource()
        self.run_command()

    def test_results_are_read_only(self):
        for model in ("linkcheckrun", "linkcheck"):
            self.assertEqual(self.client.get(reverse(f"admin:linkcheck_{model}_changelist")).status_code, 200)
            self.assertEqual(self.client.get(reverse(f"admin:linkcheck_{model}_add")).status_code, 403)
        page = reverse("admin:linkcheck_linkcheck_change", args=[LinkCheck.objects.first().pk])
        self.assertEqual(self.client.get(page).status_code, 200)
        self.assertEqual(self.client.post(page, {"result": "broken"}).status_code, 403)

    def test_filters_and_search(self):
        url = reverse("admin:linkcheck_linkcheck_changelist")
        run = LinkCheckRun.objects.get()
        self.assertContains(self.client.get(url, {"result__exact": "works", "run__id__exact": run.pk}), "2 link checks")
        self.assertContains(self.client.get(url, {"q": "tool.example.org"}), "2 link checks")
        self.assertContains(self.client.get(url, {"q": "nothing"}), "0 link checks")

    def test_record_lists_show_link_columns_and_forms_do_not_edit_them(self):
        for name, obj in [("tools_tool", self.record), ("resources_resourceitem", self.item)]:
            self.assertContains(self.client.get(reverse(f"admin:{name}_changelist")), "column-link_fail_count")
            self.assertNotContains(self.client.get(reverse(f"admin:{name}_change", args=[obj.pk])), 'name="link_fail_count"')
        inline = self.client.get(reverse("admin:resources_resourcecategory_change", args=[self.resource_category.pk]))
        self.assertNotContains(inline, "link_fail_count")
        self.assertNotContains(inline, "link_auto_flagged")

    def test_curator_can_still_delete_a_checked_tool(self):
        curator = get_user_model().objects.create_user(email="c@example.com", password="pw-12345678", is_staff=True)
        curator.user_permissions.set(Permission.objects.filter(codename__in=["view_tool", "delete_tool"]))
        self.client.force_login(curator, backend="django.contrib.auth.backends.ModelBackend")
        self.client.post(reverse("admin:tools_tool_delete", args=[self.record.pk]), {"post": "yes"})
        self.assertFalse(Tool.objects.filter(pk=self.record.pk).exists())
        self.assertEqual(LinkCheck.objects.count(), 1)  # the resource's

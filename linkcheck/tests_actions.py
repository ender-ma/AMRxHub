"""Tests for what the link checker does with its results: the safety stop,
strikes, flagging, recovery, human decisions, the admin filter and the digest."""
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.db.models.fields.files import FieldFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from linkcheck import actions, checker
from linkcheck.models import LinkCheck, LinkCheckRun
from linkcheck.tests import CatalogueTestCase
from resources.models import ResourceItem
from tools.models import Tool

CURATORS = ["curator@example.com", "second@example.com"]
BACKEND = "django.contrib.auth.backends.ModelBackend"


@override_settings(LINK_CHECK_REPORT_EMAILS=CURATORS)
class ActionTestCase(CatalogueTestCase):
    def run_with(self, **answers):
        """Run the checker with a fixed answer per record's URL: PAGE unless named by host,
        for example run_with(page="broken", other="works")."""
        def answer(session, url, config, log):
            result = answers.get(checker.site(url).split(".")[0], answers.get("page", "works"))
            reason, status = {"broken": ("404", 404), "works": ("200", 200), "unsure": ("403: refused", 403),
                              "moved": ("Permanently moved to another site", 200), "timeout": ("timeout", None)}[result]
            return checker.Outcome(
                "broken" if result == "timeout" else result, reason, status, 5, "GET", 1,
                "https://new.example.net/app" if result == "moved" else "", timezone.now())

        mail.outbox.clear()
        with mock.patch.object(checker, "check_url", answer):
            return self.run_command()

    def days_pass(self, days=7):
        for model in (Tool, ResourceItem):
            for record in model.objects.exclude(link_last_strike_at=None):
                model.objects.filter(pk=record.pk).update(
                    link_last_strike_at=record.link_last_strike_at - timedelta(days=days))
        for check in LinkCheck.objects.all():
            LinkCheck.objects.filter(pk=check.pk).update(checked_at=check.checked_at - timedelta(days=days))

    def flag(self, record):
        """Flag a record the real way: broken on two weekly runs."""
        self.run_with(page="broken")
        self.days_pass()
        self.run_with(page="broken")
        record.refresh_from_db()
        self.assertTrue(record.link_auto_flagged)

    def assertState(self, record, status, strikes, flagged):
        record.refresh_from_db()
        self.assertEqual(
            (record.approval_status, record.link_fail_count, record.link_auto_flagged), (status, strikes, flagged))


class FlaggingTests(ActionTestCase):
    def test_two_weekly_strikes_flag_tools_and_resources(self):
        for make in (self.tool, self.resource):
            with self.subTest(make=make.__name__):
                record = make()
                self.run_with(page="broken")
                self.assertState(record, "approved", 1, False)
                self.days_pass()
                self.run_with(page="timeout")
                self.assertState(record, "pending", 2, True)
                self.assertIsNotNone(record.link_auto_flagged_at)
                first, second = [
                    f"{day.day} {day:%b %Y}" for day in (
                        timezone.localtime() - timedelta(days=7), timezone.localtime())]
                self.assertEqual(
                    record.rejection_reason,
                    f"Automatic: link broken on 2 weekly checks (404 on {first}, timeout on {second})")

    def test_second_run_in_the_same_week_adds_no_strike(self):
        tool = self.tool()
        self.run_with(page="broken")
        self.days_pass(5)
        self.run_with(page="broken")
        self.assertState(tool, "approved", 1, False)
        self.assertEqual(LinkCheck.objects.filter(is_strike=True).count(), 1)
        self.days_pass(1)
        self.run_with(page="broken")
        self.assertState(tool, "pending", 2, True)

    def test_results_between_strikes(self):
        for result, strikes in [("works", 0), ("moved", 0), ("unsure", 1)]:
            with self.subTest(result=result):
                tool = self.tool(link_fail_count=1, link_last_strike_at=timezone.now() - timedelta(days=7))
                self.run_with(page=result)
                self.assertState(tool, "approved", strikes, False)
                tool.delete()

    @override_settings(LINK_CHECK_STRIKES=1)
    def test_number_of_strikes_is_a_setting(self):
        tool = self.tool()
        self.run_with(page="broken")
        self.assertState(tool, "pending", 1, True)
        self.assertIn("1 weekly check (404", tool.rejection_reason)

    def test_flagging_is_logged_with_the_reason_it_replaced(self):
        tool = self.tool(rejection_reason="Old note")
        self.flag(tool)
        entry = LogEntry.objects.get(object_id=str(tool.pk), content_type__model="tool")
        self.assertIn("Approved to Pending Review. Automatic: link broken", entry.change_message)
        self.assertIn('"Old note"', entry.change_message)
        self.assertEqual(entry.user.email, "link-checker@amrxhub.invalid")
        self.assertFalse(entry.user.is_active or entry.user.is_staff or entry.user.has_usable_password())

    def test_edits_made_during_the_run_are_not_overwritten(self):
        """Each step is given the record as it was before a person's edit."""
        now, broken = timezone.now(), checker.Outcome("broken", "404")
        steps = [
            (dict(link_fail_count=2), lambda stale: actions.flag("tool", stale, "url", now),
             [{"approval_status": "rejected"}, {"approval_status": "pending"}, {"is_active": False},
              {"url": "https://fixed.example.org/"}, {"link_fail_count": 0}]),
            (dict(approval_status="pending", link_auto_flagged=True), lambda stale: actions.recover(stale, "url"),
             [{"approval_status": "rejected"}, {"link_auto_flagged": False}, {"url": "https://fixed.example.org/"}]),
            (dict(), lambda stale: actions.count_strike(stale, "url", broken, now),
             [{"approval_status": "rejected"}, {"approval_status": "pending"}, {"url": "https://fixed.example.org/"}]),
        ]
        for state, step, edits in steps:
            for edit in edits:
                with self.subTest(state=state, edit=edit):
                    stale = self.tool(**state)
                    Tool.objects.filter(pk=stale.pk).update(**edit)
                    before = Tool.objects.filter(pk=stale.pk).values().get()
                    self.assertFalse(step(stale))
                    self.assertEqual(Tool.objects.filter(pk=stale.pk).values().get(), before)
            unedited = self.tool(**state)
            self.assertTrue(step(unedited))  # the same step does act without an edit
        self.assertEqual(LogEntry.objects.count(), 2)  # one flagged, one recovered

    def test_link_fixed_while_it_was_being_checked_gets_no_strike(self):
        tool = self.tool()
        real = checker.check_urls

        def fix_link(*args, **kwargs):
            Tool.objects.filter(pk=tool.pk).update(url="https://fixed.example.org/")
            return real(*args, **kwargs)

        with mock.patch("linkcheck.runner.check_urls", fix_link):
            self.run_with(page="broken")
        self.assertState(tool, "approved", 0, False)


class SafetyStopTests(ActionTestCase):
    def catalogue(self, broken, total, sites=None):
        answers = {"page": "works"}
        for n in range(total):
            if n < broken:
                host = f"bad{n % (sites or broken)}"
                answers[host] = "broken"
            else:
                host = f"good{n}"
            self.tool(f"T{n}", f"https://{host}.example.org/{n}")
        return answers

    def test_too_many_broken_links_change_nothing(self):
        answers = self.catalogue(3, 10)
        Tool.objects.filter(name="T0").update(
            link_fail_count=1, link_last_strike_at=timezone.now() - timedelta(days=7))
        flagged = self.tool("Flagged", "https://good99.example.org/", approval_status="pending", link_auto_flagged=True)
        output = self.run_with(**answers)

        run = LinkCheckRun.objects.get()
        self.assertEqual((run.status, run.broken_count, run.digest_sent), ("aborted", 3, True))
        self.assertIn("3 of 11 links, on 3 sites", run.abort_reason)
        self.assertIn("aborted", output)
        self.assertEqual(Tool.objects.get(name="T0").link_fail_count, 1)
        self.assertEqual(Tool.objects.filter(link_fail_count=0).count(), 10)
        self.assertState(flagged, "pending", 0, True)
        self.assertFalse(LinkCheck.objects.filter(is_strike=True).exists() or LogEntry.objects.exists())
        self.assertEqual(LinkCheck.objects.count(), 11)  # results are still kept

        self.assertEqual(mail.outbox[0].subject, "[AMRx Hub] Link check stopped")
        self.assertIn("The link check was stopped. 3 of 11 links", mail.outbox[0].body)

    def test_when_the_run_is_not_stopped(self):
        for label, broken, total, sites in [
            ("at the limit, not over it", 3, 15, None), ("under 10 links", 5, 9, None),
            ("broken links on only 2 sites", 6, 12, 2),
        ]:
            with self.subTest(label):
                Tool.objects.all().delete()
                self.run_with(**self.catalogue(broken, total, sites))
                self.assertEqual(LinkCheckRun.objects.first().status, "completed")
                self.assertEqual(Tool.objects.filter(link_fail_count=1).count(), broken)

    def test_shared_and_unchecked_links_do_not_count_twice(self):
        answers = self.catalogue(3, 9)
        self.tool("Shared", "https://good5.example.org/5")
        self.tool("FTP", "ftp://example.org/")
        self.run_with(**answers)  # 9 distinct links were checked, so too few to judge
        self.assertEqual(LinkCheckRun.objects.get().status, "completed")


class RecoveryTests(ActionTestCase):
    def test_flagged_record_recovers(self):
        for result in ("works", "moved"):
            with self.subTest(result=result):
                tool = self.tool()
                self.flag(tool)
                self.run_with(page=result)
                self.assertState(tool, "approved", 0, False)
                self.assertIsNone(tool.link_auto_flagged_at)
                self.assertEqual(tool.rejection_reason, "")
                entry = LogEntry.objects.filter(object_id=str(tool.pk)).first()
                self.assertIn("Pending Review to Approved", entry.change_message)
                tool.delete()
        self.assertEqual(get_user_model().objects.filter(email=actions.SYSTEM_EMAIL).count(), 1)

    def test_flagged_record_stays_flagged_while_broken_or_unsure(self):
        tool = self.tool()
        self.flag(tool)
        for result in ("broken", "unsure"):
            self.run_with(page=result)
            self.assertState(tool, "pending", 2, True)

    def test_a_reason_that_a_person_changed_is_kept(self):
        tool = self.tool()
        for text in ["Emailed the authors", "{automatic}. Emailed the authors", "{automatic}\nEmailed on 3 Dec 2026)"]:
            with self.subTest(text=text):
                self.flag(tool)
                reason = text.format(automatic=tool.rejection_reason)
                Tool.objects.filter(pk=tool.pk).update(rejection_reason=reason)
                self.run_with(page="works")
                self.assertState(tool, "approved", 0, False)
                self.assertEqual(tool.rejection_reason, reason)
                self.days_pass()

    def test_records_that_a_person_took_down_are_never_changed(self):
        pending = self.tool("P", approval_status="pending", rejection_reason="Mine")
        rejected = self.tool("R", approval_status="rejected", rejection_reason="Mine")
        for result in ("works", "broken"):
            self.run_with(page=result)
        self.assertState(pending, "pending", 0, False)
        self.assertState(rejected, "rejected", 0, False)
        self.assertEqual(pending.rejection_reason, "Mine")
        self.assertFalse(LogEntry.objects.exists())


class HumanDecisionTests(ActionTestCase):
    """Every way a person can change a status, as found in Stage 0."""

    def setUp(self):
        super().setUp()
        self.client.force_login(
            get_user_model().objects.create_superuser(email="admin@example.com", password="pw-12345678"), BACKEND)

    def submit(self, page_url, prefix="", **changes):
        """Open an admin form and submit it with some fields changed, as a browser would."""
        page = self.client.get(page_url)
        form = page.context["adminform"].form
        forms = [form] + [f for formset in page.context["inline_admin_formsets"] for f in formset.formset.forms]
        forms += [formset.formset.management_form for formset in page.context["inline_admin_formsets"]]
        data = {}
        for one in forms:
            for bound in one:
                value = bound.value()
                if value is not None and value is not False and not isinstance(value, FieldFile):
                    data[bound.html_name] = value
        data.update({prefix + name: value for name, value in changes.items()})
        response = self.client.post(page_url, data)
        self.assertEqual(response.status_code, 302, getattr(response, "context", None) and response.context.get("errors"))

    def bulk(self, action, *tools):
        self.client.post(reverse("admin:tools_tool_changelist"), {
            "action": action, "_selected_action": [tool.pk for tool in tools]})

    def tool_form(self, tool):
        return reverse("admin:tools_tool_change", args=[tool.pk])

    def test_tool_form(self):
        tool = self.tool()
        self.flag(tool)
        self.submit(self.tool_form(tool), approval_status="approved")
        self.assertState(tool, "approved", 0, False)
        self.assertIsNone(tool.link_auto_flagged_at)

    def test_bulk_actions(self):
        for action, status in [("approve_tools", "approved"), ("reject_tools", "rejected")]:
            with self.subTest(action=action):
                tool = self.tool()
                self.flag(tool)
                self.bulk(action, tool)
                self.assertState(tool, status, 0, False)
                tool.delete()

    def test_bulk_action_that_changes_nothing_keeps_strikes(self):
        tool = self.tool(link_fail_count=1)
        self.bulk("approve_tools", tool)
        self.assertState(tool, "approved", 1, False)

    def test_resource_form(self):
        item = self.resource()
        self.flag(item)
        self.submit(reverse("admin:resources_resourceitem_change", args=[item.pk]), approval_status="rejected")
        self.assertState(item, "rejected", 0, False)

    def test_resource_rows_on_the_category_page(self):
        item = self.resource()
        self.flag(item)
        reason = item.rejection_reason
        page = reverse("admin:resources_resourcecategory_change", args=[self.resource_category.pk])
        self.submit(page, "items-0-", approval_status="approved")
        self.assertState(item, "approved", 0, False)
        self.assertEqual(item.rejection_reason, reason)  # not on this page, so not wiped by it

    def test_the_checker_never_reverses_a_decision(self):
        tool = self.tool()
        self.flag(tool)
        self.bulk("reject_tools", tool)
        self.run_with(page="works")
        self.assertState(tool, "rejected", 0, False)

    def test_an_approved_record_needs_new_weekly_failures(self):
        tool = self.tool()
        self.flag(tool)
        self.submit(self.tool_form(tool), approval_status="approved")
        self.run_with(page="broken")  # the same week
        self.assertState(tool, "approved", 0, False)
        self.days_pass()
        self.run_with(page="broken")
        self.assertState(tool, "approved", 1, False)
        self.days_pass()
        self.run_with(page="broken")
        self.assertState(tool, "pending", 2, True)
        self.assertEqual(tool.rejection_reason.count("404 on"), 2)

    def test_fixing_the_link_lets_the_record_recover(self):
        tool = self.tool()
        self.flag(tool)
        self.submit(self.tool_form(tool), url="https://fixed.example.org/")
        self.assertState(tool, "pending", 0, True)
        self.run_with(page="broken", fixed="works")
        self.assertState(tool, "approved", 0, False)

    def test_other_edits_keep_the_flag(self):
        tool = self.tool()
        self.flag(tool)
        self.submit(self.tool_form(tool), institution="New institution")
        self.assertState(tool, "pending", 2, True)

    def test_link_status_filter(self):
        self.tool("Fine", "https://fine.example.org/")
        self.tool("Failing", "https://failing.example.org/")
        self.tool("Unsure", "https://unsure.example.org/")
        self.tool("Moved", "https://moved.example.org/")
        self.resource("Moved guide", "https://moved.example.org/")
        self.run_with(page="unsure")  # an older result, which must not count
        self.days_pass()
        self.run_with(page="works", failing="broken", unsure="unsure", moved="moved")
        Tool.objects.filter(name="Fine").update(link_auto_flagged=True)
        tools = reverse("admin:tools_tool_changelist")
        for value, names in [("failing", ["Failing"]), ("auto_flagged", ["Fine"]), ("unsure", ["Unsure"]),
                             ("moved", ["Moved"])]:
            response = self.client.get(tools, {"link_status": value})
            self.assertEqual([tool.name for tool in response.context["cl"].result_list], names, value)
        response = self.client.get(reverse("admin:resources_resourceitem_changelist"), {"link_status": "moved"})
        self.assertEqual([item.title for item in response.context["cl"].result_list], ["Moved guide"])


@override_settings(SITE_BASE_URL="https://staging.example.org", DEFAULT_FROM_EMAIL="hub@example.org")
class DigestTests(ActionTestCase):
    def digest(self):
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual((message.to, message.from_email), (CURATORS, "hub@example.org"))
        return message.subject, message.body, message.alternatives[0][0]

    def test_every_section(self):
        strike = dict(link_fail_count=1, link_last_strike_at=timezone.now() - timedelta(days=7))
        self.tool("Flagged & gone", "https://flag.example.org/a", **strike)
        self.tool("First strike", "https://first.example.org/a")
        self.tool("Back again", "https://back.example.org/a", approval_status="pending", link_auto_flagged=True)
        self.tool("Still down", "https://still.example.org/a", approval_status="pending", link_auto_flagged=True)
        self.resource("Check me", "https://unsure.example.org/a")
        self.resource("New home", "https://moved.example.org/a")
        self.tool("Healthy", "https://healthy.example.org/a")
        self.run_with(flag="broken", first="broken", still="broken", unsure="unsure", moved="moved")
        subject, text, html = self.digest()

        self.assertEqual(subject, "[AMRx Hub] Link check: 1 flagged")
        self.assertIn("Link check finished: 2 works, 3 broken, 1 unsure, 1 moved, 0 not checked.", text)
        blocks = {block.split("\n")[0].split(":")[0].split(" (")[0]: block for block in text.split("\n\n")}
        for title, expected in [
            ("Newly flagged", ["Flagged & gone", "Automatic: link broken"]),
            ("Failing", ["First strike", "https://first.example.org/a - 404 (strike 1 of 2)"]),
            ("Recovered", ["Back again"]),
            ("Still flagged and still broken", ["Still down"]),
            ("Unsure", ["Check me", "403"]),
            ("Moved", ["New home", "https://moved.example.org/a -> https://new.example.net/app"]),
        ]:
            for part in expected:
                self.assertIn(part, blocks[title])
        self.assertNotIn("Healthy", text)
        admin = "https://staging.example.org" + reverse("admin:index")
        self.assertIn(f"Tools: {admin}tools/tool/?link_status=auto_flagged", blocks["Newly flagged"])
        self.assertIn(f"Resources: {admin}resources/resourceitem/?link_status=moved", blocks["Moved"])
        self.assertNotIn("Tools:", blocks["Moved"])
        self.assertIn("Flagged &amp; gone", html)
        self.assertIn('link_status=moved">Resources</a>', html)

    def test_all_clear_is_a_single_line(self):
        self.tool(), self.resource()
        self.run_with(page="works")
        subject, text, _ = self.digest()
        self.assertEqual(subject, "[AMRx Hub] Link check: all links passed")
        self.assertEqual(text, "All 2 links passed.\n")

    def test_a_flagged_paid_placement_is_marked(self):
        today = timezone.localdate()
        paid = dict(is_sponsored=True, sponsor_name="Acme", sponsored_from=today, sponsored_until=today)
        self.tool("Paid", **paid)
        self.run_with(page="broken")
        self.assertIn("Paid [SPONSORED: Acme]", self.digest()[1])
        Tool.objects.update(sponsored_from=today - timedelta(days=9), sponsored_until=today - timedelta(days=1))
        self.run_with(page="broken")
        self.assertNotIn("SPONSORED", self.digest()[1])

    def test_failure_to_send_is_logged_and_does_not_fail_the_run(self):
        self.tool()
        with mock.patch("linkcheck.digest.send_mail", side_effect=OSError("no mail server")):
            with self.assertLogs("linkcheck.digest", "ERROR"):
                output = self.run_with(page="works")
        run = LinkCheckRun.objects.get()
        self.assertEqual((run.status, run.digest_sent), ("completed", False))
        self.assertIn("not sent", output)

    @override_settings(LINK_CHECK_REPORT_EMAILS=[])
    def test_no_recipients(self):
        with self.assertLogs("linkcheck.digest", "WARNING"):
            self.run_with(page="works")
        self.assertEqual(mail.outbox, [])
        self.assertFalse(LinkCheckRun.objects.get().digest_sent)

    def test_dry_run_sends_and_changes_nothing(self):
        tool = self.tool()
        with mock.patch.object(checker, "check_url", return_value=checker.Outcome("broken", "404")):
            self.run_command("--dry-run")
        self.assertEqual(mail.outbox, [])
        self.assertState(tool, "approved", 0, False)


class WeeklyScheduleTests(ActionTestCase):
    """run_daily_jobs runs the link check, but only once a week."""

    def daily_jobs(self):
        with mock.patch.object(checker, "check_url", return_value=checker.Outcome(
                "works", "200", 200, 5, "GET", 1, "", timezone.now())):
            call_command("run_daily_jobs", stdout=StringIO())

    def move_runs_back(self, **ago):
        LinkCheckRun.objects.update(started_at=timezone.now() - timedelta(**ago))

    def test_runs_once_a_week(self):
        self.tool()
        self.daily_jobs()
        run = LinkCheckRun.objects.get()
        self.assertEqual((run.status, run.trigger, run.works_count), ("completed", "schedule", 1))
        self.move_runs_back(days=6)
        self.daily_jobs()
        self.assertEqual(LinkCheckRun.objects.count(), 1)
        self.move_runs_back(days=7, minutes=-5)  # the daily job started a little early
        self.daily_jobs()
        self.assertEqual(LinkCheckRun.objects.count(), 2)

    def test_manual_and_failed_runs_do_not_delay_it(self):
        for trigger, status in (("manual", "completed"), ("schedule", "failed")):
            with self.subTest(trigger=trigger, status=status):
                LinkCheckRun.objects.all().delete()
                LinkCheckRun.objects.create(started_at=timezone.now(), trigger=trigger, status=status)
                self.daily_jobs()
                self.assertEqual(LinkCheckRun.objects.count(), 2)

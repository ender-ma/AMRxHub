import time
from datetime import datetime
from zoneinfo import ZoneInfo

import responses
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache, caches
from django.core.cache.backends.locmem import LocMemCache
from django.test import TestCase, override_settings
from django.urls import reverse

from linkcheck.runner import find_targets
from resources.models import ResourceItem
from tools.models import Tool

from . import submissions as workflow
from .antispam import started_token
from .duplicates import normalise_url
from .models import Submission, SubmissionRevision
from .workdays import working_days_between

User = get_user_model()
LAGOS = ZoneInfo("Africa/Lagos")


def old_token():
    return started_token(at=time.time() - 10)


def tool_data(**overrides):
    return {
        "name": "SuperAMR", "short_description": "Predicts resistance genes.",
        "description": "Upload a genome and get a list of resistance genes.", "category": "9001",
        "url": "https://superamr.example.org/run", "tool_type": "web", "institution": "Test University",
        "version": "1.0", "author": "A. Researcher", "license": "MIT", "features": "", "requirements": "",
        "relationship": "developer", "reviewer_notes": "", "credit_name": "Ada Lovelace",
        "confirm_criteria": "on", "confirm_rights": "on", "website": "", "started": old_token(), **overrides,
    }


def resource_data(**overrides):
    return {
        "category": "9201", "title": "AMR Atlas", "description": "Maps of resistance worldwide.",
        "link": "https://atlas.example.org/", "link_text": "", "relationship": "user",
        "confirm_criteria": "on", "confirm_rights": "on", "website": "", "started": old_token(), **overrides,
    }


@override_settings(SITE_BASE_URL="https://amrx.test")
class SubmissionTestCase(TestCase):
    fixtures = ["test_catalog"]

    def setUp(self):
        cache.clear()
        caches["shared"].clear()
        self.user = self.make_user("ada@example.com", first_name="Ada", last_name="Lovelace")
        self.client.force_login(self.user)

    def make_user(self, email, verified=True, **extra):
        return User.objects.create_user(email=email, password="pw-12345678", is_email_verified=verified, **extra)

    def make_staff(self, email="curator@example.com"):
        return User.objects.create_user(email=email, password="pw-12345678", is_staff=True, is_superuser=True,
                                        is_email_verified=True, first_name="Cora", last_name="Curator")

    def suggest(self, kind="tool", data=None, **headers):
        """Fill in the form, then submit it from the preview. Returns the final response."""
        data = data or (tool_data() if kind == "tool" else resource_data())
        response = self.client.post(reverse("feedback:suggest_form", args=[kind]), data, **headers)
        if response.status_code != 302:
            return response
        return self.client.post(reverse("feedback:suggest_preview", args=[kind]), **headers)

    def submitted(self, kind="tool", **overrides):
        data = tool_data(**overrides) if kind == "tool" else resource_data(**overrides)
        response = self.suggest(kind, data)
        self.assertEqual(response.status_code, 302, getattr(response, "context", None) and
                         response.context.get("form") and response.context["form"].errors)
        return Submission.objects.latest("pk")


class SeveralWorkersTests(SubmissionTestCase):
    """Each Gunicorn worker has its own default cache, so the answers kept in
    the session between the form and Submit must not depend on it."""

    def test_suggestion_survives_a_change_of_worker(self):
        original = caches["default"]
        self.addCleanup(caches.__setitem__, "default", original)
        workers = [LocMemCache(f"test-worker-{number}", {}) for number in range(3)]
        form, preview = (reverse(f"feedback:suggest_{page}", args=["tool"]) for page in ("form", "preview"))
        for worker in workers:  # every worker has already seen this session
            worker.clear()
            caches["default"] = worker
            self.client.get(form)
        caches["default"] = workers[0]
        self.assertRedirects(self.client.post(form, tool_data()), preview, fetch_redirect_response=False)
        caches["default"] = workers[1]
        self.assertContains(self.client.get(preview), "SuperAMR")
        caches["default"] = workers[2]
        self.client.post(preview)
        self.assertEqual(Submission.objects.get().submitter, self.user)
        self.assertEqual(mail.outbox[0].to, [self.user.email])


class GuidedFlowTests(SubmissionTestCase):
    def test_start_page_is_public(self):
        self.client.logout()
        response = self.client.get(reverse("feedback:suggest_start"))
        self.assertContains(response, "Suggest a tool")
        self.assertContains(response, "Suggest a resource")
        self.assertContains(response, reverse("curation_policy") + "#what-we-list")

    def test_sign_in_required_and_brings_you_back(self):
        self.client.logout()
        url = reverse("feedback:suggest_form", args=["tool"])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(f"next={url}", response["Location"])
        self.assertEqual(self.client.post(url, tool_data()).status_code, 302)
        self.assertFalse(Submission.objects.exists())

    def test_verified_email_required(self):
        self.client.force_login(self.make_user("new@example.com", verified=False))
        response = self.client.get(reverse("feedback:suggest_form", args=["tool"]))
        self.assertRedirects(response, reverse("profil:profile"), fetch_redirect_response=False)

    def test_unknown_kind_is_404(self):
        self.assertEqual(self.client.get(reverse("feedback:suggest_form", args=["other"])).status_code, 404)

    def test_form_offers_grouped_categories_and_prefills_display_name(self):
        response = self.client.get(reverse("feedback:suggest_form", args=["tool"]))
        self.assertContains(response, '<optgroup label="Organism-specific">')
        self.assertContains(response, '<optgroup label="General use">')
        self.assertContains(response, 'value="Ada Lovelace"')
        self.assertNotContains(response, 'name="approval_status"')

    def test_preview_then_submit_creates_pending_record(self):
        response = self.client.post(reverse("feedback:suggest_form", args=["tool"]), tool_data())
        self.assertRedirects(response, reverse("feedback:suggest_preview", args=["tool"]))
        preview = self.client.get(reverse("feedback:suggest_preview", args=["tool"]))
        self.assertContains(preview, "SuperAMR")
        self.assertContains(preview, "I develop or maintain it")
        self.assertFalse(Tool.objects.filter(name="SuperAMR").exists())  # nothing saved before Submit

        response = self.client.post(reverse("feedback:suggest_preview", args=["tool"]))
        submission = Submission.objects.get()
        self.assertRedirects(response, reverse("feedback:suggest_thanks", args=[submission.pk]))
        tool = submission.tool
        self.assertEqual((tool.approval_status, tool.is_active, tool.added_by), ("pending", True, self.user))
        self.assertEqual((submission.status, submission.kind, submission.submitter), ("submitted", "tool", self.user))
        self.assertEqual(submission.revisions.get().data["name"], "SuperAMR")
        entry = LogEntry.objects.get(object_id=str(tool.pk), content_type__model="tool")
        self.assertEqual(entry.user, self.user)

    def test_edit_from_preview_keeps_answers(self):
        self.client.post(reverse("feedback:suggest_form", args=["tool"]), tool_data(name="Kept Name"))
        response = self.client.get(reverse("feedback:suggest_form", args=["tool"]) + "?edit=1")
        self.assertContains(response, 'value="Kept Name"')

    def test_errors_keep_what_was_typed(self):
        response = self.client.post(reverse("feedback:suggest_form", args=["tool"]),
                                    tool_data(institution="", description="My long text"))
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "My long text", status_code=400)
        self.assertContains(response, "This field is required.", status_code=400)

    def test_required_core_fields(self):
        for field in ("name", "short_description", "description", "url", "institution", "version", "author",
                      "license", "category"):
            with self.subTest(field=field):
                response = self.client.post(reverse("feedback:suggest_form", args=["tool"]), tool_data(**{field: ""}))
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.context["form"].errors)

    def test_confirmations_required(self):
        response = self.client.post(reverse("feedback:suggest_form", args=["tool"]),
                                    tool_data(confirm_criteria="", confirm_rights=""))
        self.assertEqual(set(response.context["form"].errors), {"confirm_criteria", "confirm_rights"})

    def test_link_must_be_http(self):
        response = self.client.post(reverse("feedback:suggest_form", args=["tool"]),
                                    tool_data(url="ftp://files.example.org/tool"))
        self.assertIn("url", response.context["form"].errors)

    def test_only_active_categories(self):
        response = self.client.post(reverse("feedback:suggest_form", args=["tool"]), tool_data(category="12345"))
        self.assertIn("category", response.context["form"].errors)

    def test_resource_link_text_defaults_to_visit_title(self):
        submission = self.submitted("resource")
        self.assertEqual(submission.resource.link_text, "Visit AMR Atlas")
        self.assertEqual(submission.resource.approval_status, "pending")

    def test_admin_only_fields_cannot_be_posted(self):
        submission = self.submitted(approval_status="approved", is_featured="on", is_active="", is_sponsored="on",
                                    sponsor_name="X", rejection_reason="hack", click_count="99")
        tool = submission.tool
        self.assertEqual((tool.approval_status, tool.is_featured, tool.is_active, tool.is_sponsored,
                          tool.rejection_reason, tool.click_count), ("pending", False, True, False, "", 0))

    def test_credit_needs_a_name(self):
        response = self.client.post(reverse("feedback:suggest_form", args=["tool"]),
                                    tool_data(credit_wanted="on", credit_name=""))
        self.assertIn("credit_name", response.context["form"].errors)
        submission = self.submitted(credit_wanted="on", credit_name="Ada L.")
        self.assertEqual((submission.credit_wanted, submission.credit_name), (True, "Ada L."))


class NeverPublicTests(SubmissionTestCase):
    def test_submitted_records_appear_nowhere_public(self):
        tool = self.submitted().tool
        resource = self.submitted("resource").resource
        self.client.logout()
        cache.clear()
        checks = [
            (reverse("tools:tool_detail", args=[tool.pk]), 404),
            (reverse("tools:tool_access", args=[tool.pk]), 404),
            (reverse("resources:resource_detail", args=[resource.pk]), 404),
            (reverse("resources:resource_access", args=[resource.pk]), 404),
            (reverse("api:tool-detail", args=[tool.slug]), 404),
            (reverse("api:resource-detail", args=[resource.slug]), 404),
        ]
        for url, status in checks:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, status)
        pages = [reverse("tools:category_tools", args=[9001]), reverse("resources:category_resources", args=[9201]),
                 reverse("search_catalog"), reverse("sitemap"), reverse("api:tool-list"), reverse("api:resource-list"),
                 reverse("api:export-json"), reverse("api:export-csv"), reverse("tools:tools_home")]
        for url in pages:
            with self.subTest(url=url):
                body = self.client.get(url).content.decode()
                self.assertNotIn("SuperAMR", body)
                self.assertNotIn("AMR Atlas", body)
        targets = {(t.kind, t.pk) for t in find_targets()}
        self.assertNotIn(("tool", tool.pk), targets)
        self.assertNotIn(("resource", resource.pk), targets)

    def test_tool_in_inactive_category_not_public(self):
        Tool.objects.filter(pk=9101).update(category=9001)
        from tools.models import ToolCategory
        ToolCategory.objects.filter(pk=9001).update(is_active=False)
        cache.clear()
        self.assertEqual(self.client.get(reverse("tools:tool_detail", args=[9101])).status_code, 404)
        self.assertNotIn("ResFinder", self.client.get(reverse("search_catalog")).content.decode())


class DuplicateTests(SubmissionTestCase):
    def test_url_normalisation(self):
        self.assertEqual(normalise_url("HTTPS://WWW.Example.org/Tool/?utm_source=x&id=2#top"),
                         normalise_url("http://example.org/Tool?id=2"))
        self.assertNotEqual(normalise_url("https://example.org/a"), normalise_url("https://example.org/b"))

    def test_same_url_warns_and_links_existing_listing(self):
        response = self.client.post(reverse("feedback:suggest_form", args=["tool"]),
                                    tool_data(url="http://WWW.genepi.food.dtu.dk/resfinder/?utm_medium=x#a"))
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "already on AMRx Hub", status_code=400)
        self.assertContains(response, reverse("tools:tool_detail", args=[9101]), status_code=400)
        self.assertIn("not_duplicate", response.context["form"].errors)

    def test_same_name_any_case_and_any_status(self):
        for name in ("resfinder", "PENDING EXAMPLE TOOL"):
            with self.subTest(name=name):
                response = self.client.post(reverse("feedback:suggest_form", args=["tool"]), tool_data(name=name))
                self.assertIn("not_duplicate", response.context["form"].errors)
        # A pending record isn't public, so it isn't linked
        self.assertNotContains(response, reverse("tools:tool_detail", args=[9103]), status_code=400)

    def test_matches_resources_and_open_submissions(self):
        self.submitted()
        response = self.client.post(reverse("feedback:suggest_form", args=["resource"]),
                                    resource_data(title="Another", link="https://superamr.example.org/run/"))
        self.assertIn("not_duplicate", response.context["form"].errors)

    def test_mine_is_different_continues(self):
        submission = self.submitted(name="ResFinder", not_duplicate="on")
        self.assertEqual(submission.tool.name, "ResFinder")


class SpamTests(SubmissionTestCase):
    def test_honeypot(self):
        response = self.suggest(data=tool_data(website="spam"))
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Submission.objects.exists())

    def test_too_fast_and_missing_token(self):
        for token in (started_token(), ""):
            with self.subTest(token=bool(token)):
                self.assertEqual(self.suggest(data=tool_data(started=token)).status_code, 400)
        self.assertFalse(Submission.objects.exists())

    def test_five_a_day_per_user(self):
        for n in range(5):
            self.submitted(name=f"Tool {n}", url=f"https://t{n}.example.org/")
        response = self.suggest(data=tool_data(name="Tool 6", url="https://t6.example.org/"))
        self.assertRedirects(response, reverse("feedback:suggest_preview", args=["tool"]))
        self.assertEqual(Submission.objects.count(), 5)

    def test_five_a_day_per_ip(self):
        for n in range(5):
            self.client.force_login(self.make_user(f"u{n}@example.com"))
            self.suggest(data=tool_data(name=f"Tool {n}", url=f"https://t{n}.example.org/"),
                         HTTP_X_REAL_IP="198.51.100.7")
        self.client.force_login(self.make_user("sixth@example.com"))
        self.suggest(data=tool_data(name="Tool 6", url="https://t6.example.org/"), HTTP_X_REAL_IP="198.51.100.7")
        self.assertEqual(Submission.objects.count(), 5)


class SubmitterPageTests(SubmissionTestCase):
    def test_list_and_detail(self):
        submission = self.submitted()
        listing = self.client.get(reverse("feedback:my_submissions"))
        self.assertContains(listing, "SuperAMR")
        self.assertContains(listing, "Waiting for a reviewer")
        detail = self.client.get(reverse("feedback:submission_detail", args=[submission.pk]))
        self.assertContains(detail, "You can edit it until a reviewer starts.")
        self.assertContains(detail, reverse("feedback:submission_edit", args=[submission.pk]))

    def test_other_users_get_404(self):
        submission = self.submitted()
        self.client.force_login(self.make_user("eve@example.com"))
        for name in ("submission_detail", "submission_edit"):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(f"feedback:{name}", args=[submission.pk])).status_code, 404)
        for name in ("submission_withdraw", "submission_remove_credit", "submission_send_back"):
            with self.subTest(name=name):
                self.assertEqual(self.client.post(reverse(f"feedback:{name}", args=[submission.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("feedback:my_submissions")), "SuperAMR")

    def test_staff_can_see_a_submission(self):
        submission = self.submitted()
        self.client.force_login(self.make_staff())
        self.assertEqual(self.client.get(reverse("feedback:submission_detail", args=[submission.pk])).status_code, 200)

    def test_account_menu_links_my_submissions(self):
        self.assertContains(self.client.get(reverse("home")), reverse("feedback:my_submissions"))


class EditTests(SubmissionTestCase):
    def edit(self, submission, **overrides):
        return self.client.post(reverse("feedback:submission_edit", args=[submission.pk]), tool_data(**overrides))

    def test_edit_while_submitted_saves_a_revision(self):
        submission = self.submitted()
        response = self.edit(submission, version="2.0", description="Better text")
        self.assertRedirects(response, reverse("feedback:submission_detail", args=[submission.pk]))
        submission.tool.refresh_from_db()
        self.assertEqual((submission.tool.version, submission.tool.approval_status), ("2.0", "pending"))
        latest = submission.revisions.first()
        self.assertEqual(latest.number, 2)
        self.assertEqual(workflow.changed_fields(latest), {"version", "description"})

    def test_edit_form_is_prefilled(self):
        submission = self.submitted()
        response = self.client.get(reverse("feedback:submission_edit", args=[submission.pk]))
        self.assertContains(response, 'value="SuperAMR"')
        self.assertContains(response, "Save changes")

    def test_edit_is_not_its_own_duplicate(self):
        submission = self.submitted()
        self.assertEqual(self.edit(submission).status_code, 302)

    def test_edit_blocked_in_review(self):
        submission = self.submitted()
        workflow.start_review(self.make_staff(), submission)
        response = self.client.get(reverse("feedback:submission_edit", args=[submission.pk]), follow=True)
        self.assertContains(response, "A reviewer has started looking at this")
        self.edit(submission, version="9.9")
        submission.tool.refresh_from_db()
        self.assertEqual(submission.tool.version, "1.0")
        self.assertEqual(submission.revisions.count(), 1)

    def test_reviewer_starting_while_submitter_edits(self):
        """The submitter opened the edit form; a reviewer starts before they save."""
        submission = self.submitted()
        self.client.get(reverse("feedback:submission_edit", args=[submission.pk]))
        staff = self.make_staff()
        self.assertTrue(workflow.start_review(staff, submission))
        response = self.edit(submission, version="9.9")
        self.assertRedirects(response, reverse("feedback:submission_detail", args=[submission.pk]))
        submission.refresh_from_db()
        submission.tool.refresh_from_db()
        self.assertEqual((submission.status, submission.reviewer), ("in_review", staff))
        self.assertEqual(submission.tool.version, "1.0")

    def test_start_review_after_a_withdrawal_changes_nothing(self):
        submission = self.submitted()
        self.client.post(reverse("feedback:submission_withdraw", args=[submission.pk]))
        self.assertFalse(workflow.start_review(self.make_staff(), submission))
        submission.refresh_from_db()
        self.assertEqual((submission.status, submission.reviewer), ("withdrawn", None))

    def test_edit_after_information_request_then_send_back(self):
        submission = self.submitted()
        staff = self.make_staff()
        workflow.start_review(staff, submission)
        Submission.objects.filter(pk=submission.pk).update(status="info_requested", missing_details="A version")
        mail.outbox.clear()
        self.assertEqual(self.edit(submission, version="3.0").status_code, 302)
        self.assertEqual(mail.outbox[-1].to, [staff.email])  # the reviewer hears about the edit
        detail = self.client.get(reverse("feedback:submission_detail", args=[submission.pk]))
        self.assertContains(detail, "Send back to the reviewer")
        self.assertContains(detail, "A version")
        self.client.post(reverse("feedback:submission_send_back", args=[submission.pk]))
        submission.refresh_from_db()
        self.assertEqual((submission.status, submission.reviewer), ("in_review", staff))
        self.assertEqual(mail.outbox[-1].subject, "Suggestion sent back to you: SuperAMR")

    def test_withdraw_rejects_the_record(self):
        submission = self.submitted()
        self.client.post(reverse("feedback:submission_withdraw", args=[submission.pk]))
        submission.refresh_from_db()
        submission.tool.refresh_from_db()
        self.assertEqual((submission.status, submission.decision_code), ("withdrawn", "withdrawn"))
        self.assertEqual(submission.tool.approval_status, "rejected")
        self.client.post(reverse("feedback:submission_withdraw", args=[submission.pk]))  # twice: no change
        self.assertEqual(Submission.objects.get().status, "withdrawn")

    def test_remove_credit_any_time(self):
        submission = self.submitted(credit_wanted="on")
        Submission.objects.filter(pk=submission.pk).update(status="accepted")
        self.client.post(reverse("feedback:submission_remove_credit", args=[submission.pk]))
        submission.refresh_from_db()
        self.assertEqual((submission.credit_wanted, submission.credit_name), (False, ""))


@override_settings(SUBMISSIONS_INBOX_EMAIL="inbox@example.org", SUBMISSIONS_CC_ORGANISM_TOOLS=["org@example.org"],
                   SUBMISSIONS_CC_OTHER=["general@example.org"])
class EmailTests(SubmissionTestCase):
    def test_submitter_and_inbox_emails(self):
        submission = self.submitted()
        received, inbox = mail.outbox
        self.assertEqual(received.to, ["ada@example.com"])
        self.assertEqual(received.subject, "We've received your suggestion: SuperAMR")
        self.assertIn("within 10 working days", received.body)
        self.assertIn(f"https://amrx.test/account/submissions/{submission.pk}/edit/", received.body)
        self.assertIn(f"https://amrx.test/account/submissions/{submission.pk}/#withdraw", received.body)
        self.assertIn("You can edit it until a reviewer starts", received.body)

        self.assertEqual((inbox.to, inbox.cc), (["inbox@example.org"], ["org@example.org"]))
        self.assertIn("organism-specific tool", inbox.body)
        self.assertIn("Suggested by: Ada Lovelace", inbox.body)
        self.assertIn(f"https://amrx.test/admin/feedback/submission/{submission.pk}/change/", inbox.body)
        self.assertNotIn("ada@example.com", inbox.body)

    def test_general_tools_and_resources_copy_the_other_curator(self):
        self.submitted(category="9002")
        self.assertEqual(mail.outbox[1].cc, ["general@example.org"])
        mail.outbox.clear()
        self.submitted("resource")
        self.assertEqual(mail.outbox[1].cc, ["general@example.org"])
        self.assertIn("resource", mail.outbox[1].body)

    @override_settings(SUBMISSIONS_INBOX_EMAIL="")
    def test_without_an_inbox_the_curator_is_emailed_directly(self):
        self.submitted()
        self.assertEqual((mail.outbox[1].to, mail.outbox[1].cc), (["org@example.org"], []))


class AdminTests(SubmissionTestCase):
    def setUp(self):
        super().setUp()
        self.submission = self.submitted()
        self.staff = self.make_staff()
        self.client.force_login(self.staff)

    def test_queue_lists_submissions_with_filters(self):
        url = reverse("admin:feedback_submission_changelist")
        response = self.client.get(url + "?kind__exact=tool&status__exact=submitted")
        self.assertContains(response, "SuperAMR")
        self.assertContains(response, "Ada Lovelace")
        self.assertNotContains(response, "ada@example.com")

    def test_start_review(self):
        page = self.client.get(reverse("admin:feedback_submission_change", args=[self.submission.pk]))
        self.assertContains(page, "Start review")
        self.assertContains(page, "Revision 1")
        self.client.post(reverse("admin:feedback_submission_start_review", args=[self.submission.pk]))
        self.submission.refresh_from_db()
        self.assertEqual((self.submission.status, self.submission.reviewer), ("in_review", self.staff))
        self.assertTrue(LogEntry.objects.filter(user=self.staff, change_message="Review started.").exists())

    def test_nobody_reviews_their_own_submission(self):
        superuser_own = self.make_staff("boss@example.com")
        self.client.force_login(superuser_own)
        own = self.submitted(name="Own tool", url="https://own.example.org/")
        page = self.client.get(reverse("admin:feedback_submission_change", args=[own.pk]))
        self.assertContains(page, "please pass it to another editor")
        self.assertNotContains(page, 'value="Start review"')
        response = self.client.post(reverse("admin:feedback_submission_start_review", args=[own.pk]), follow=True)
        self.assertContains(response, "please pass it to another editor")
        own.refresh_from_db()
        self.assertEqual(own.status, "submitted")

    @responses.activate
    def test_check_link_now_shows_result_without_saving(self):
        responses.add(responses.HEAD, "https://superamr.example.org/run", status=200)
        response = self.client.post(reverse("admin:feedback_submission_check_link", args=[self.submission.pk]),
                                    follow=True)
        self.assertContains(response, "Link check: works")
        self.submission.tool.refresh_from_db()
        self.assertIsNone(self.submission.tool.link_checked_at)

    def test_tool_admin_locks_status_and_links_the_submission(self):
        page = self.client.get(reverse("admin:tools_tool_change", args=[self.submission.tool_id]))
        self.assertContains(page, "Decide this submission")
        self.assertNotContains(page, 'name="approval_status"')

    def test_bulk_approve_skips_records_under_review(self):
        url = reverse("admin:tools_tool_changelist")
        self.client.post(url, {"action": "approve_tools", "_selected_action": [self.submission.tool_id, 9103]})
        self.assertEqual(Tool.objects.get(pk=self.submission.tool_id).approval_status, "pending")
        self.assertEqual(Tool.objects.get(pk=9103).approval_status, "approved")

    def test_resource_admin_locks_status(self):
        self.client.force_login(self.user)
        resource_submission = self.submitted("resource")
        self.client.force_login(self.staff)
        page = self.client.get(reverse("admin:resources_resourceitem_change", args=[resource_submission.resource_id]))
        self.assertContains(page, "Decide this submission")
        self.assertNotContains(page, 'name="approval_status"')

    def test_record_with_a_submission_cannot_be_deleted(self):
        from django.db.models import ProtectedError
        with self.assertRaises(ProtectedError):
            self.submission.tool.delete()


class AccountDeletionTests(SubmissionTestCase):
    def test_submission_survives_without_the_account(self):
        submission = self.submitted()
        self.user.delete()
        submission.refresh_from_db()
        self.assertIsNone(submission.submitter)
        self.assertEqual(SubmissionRevision.objects.filter(submission=submission).count(), 1)
        self.assertEqual(workflow.display_name(submission.submitter), "A deleted account")


class WorkingDayTests(TestCase):
    def test_weekends_are_skipped(self):
        friday = datetime(2026, 12, 18, 10, tzinfo=LAGOS)
        self.assertEqual(working_days_between(friday, datetime(2026, 12, 21, 9, tzinfo=LAGOS)), 1)  # Monday
        self.assertEqual(working_days_between(friday, datetime(2026, 12, 20, 9, tzinfo=LAGOS)), 0)  # Sunday
        self.assertEqual(working_days_between(friday, datetime(2027, 1, 1, 9, tzinfo=LAGOS)), 10)


class EntryPointTests(SubmissionTestCase):
    def test_suggest_links(self):
        start = reverse("feedback:suggest_start")
        for url in (reverse("home"), reverse("tools:tools_home"), reverse("resources:resources_list")):
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), f'href="{start}"')
        self.assertContains(self.client.get(reverse("tools:tools_home")), "Can't find it? Suggest a tool or resource")
        self.assertContains(self.client.get(reverse("curation_policy")), start)

    def test_not_on_tool_detail_pages(self):
        body = self.client.get(reverse("tools:tool_detail", args=[9101])).content.decode()
        main = body.split("<main", 1)[1].split("</main>", 1)[0]
        self.assertNotIn(reverse("feedback:suggest_start"), main)

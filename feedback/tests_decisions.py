from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.admin.models import LogEntry
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.urls import reverse

from resources.models import ResourceItem
from tools.models import Tool

from . import decisions, housekeeping
from .decisions import D
from .models import Submission
from .tests_submissions import SubmissionTestCase, tool_data


class DecisionTestCase(SubmissionTestCase):
    def setUp(self):
        super().setUp()
        self.submission = self.submitted(credit_wanted="on", credit_name="Ada L.")
        self.reviewer = self.make_staff()
        self.client.force_login(self.reviewer)
        mail.outbox.clear()

    def decide(self, code, submission=None, **kwargs):
        submission = submission or self.submission
        submission.refresh_from_db()
        subject, body = decisions.draft_email(code, submission, kwargs.pop("duplicate_link", ""),
                                              kwargs.get("missing_details", ""))
        result = decisions.decide(submission, self.reviewer, code, submission.status, subject=subject, body=body,
                                  **kwargs)
        submission.refresh_from_db()
        return result

    def tool(self):
        return Tool.objects.get(pk=self.submission.tool_id)


class OutcomeTests(DecisionTestCase):
    def test_a1_accept(self):
        result = self.decide(D.A1)
        self.assertTrue(result.ok)
        tool = self.tool()
        self.assertEqual((tool.approval_status, tool.is_active, tool.approved_by), ("approved", True, self.reviewer))
        self.assertIsNotNone(tool.approved_at)
        self.assertEqual((tool.suggested_by_name, tool.suggested_by_user), ("Ada L.", self.user))
        self.assertEqual((self.submission.status, self.submission.decision_code), ("accepted", "A1"))
        self.assertTrue(self.submission.decision_email_sent)
        email = mail.outbox[-1]
        self.assertEqual(email.to, ["ada@example.com"])
        self.assertEqual(email.subject, "Your suggestion is now on AMRx Hub: SuperAMR")
        self.assertIn("Dear Ada,", email.body)
        self.assertIn("SuperAMR meets our inclusion criteria and has been added to AMRx Hub: "
                      f"https://amrx.test/tools/tool/{tool.pk}/", email.body)
        self.assertEqual(self.submission.decision_message, email.body)
        self.assertTrue(LogEntry.objects.filter(user=self.reviewer, object_id=str(tool.pk)).exists())
        self.assertEqual(self.client.get(reverse("tools:tool_detail", args=[tool.pk])).status_code, 200)

    def test_a1_without_consent_sets_no_credit(self):
        self.client.force_login(self.user)
        other = self.submitted(name="Quiet tool", url="https://quiet.example.org/")
        self.decide(D.A1, other)
        tool = Tool.objects.get(pk=other.tool_id)
        self.assertEqual((tool.suggested_by_name, tool.suggested_by_user), ("", None))

    def test_a2_accept_as_resource(self):
        result = self.decide(D.A2, resource_category=self.resource_category())
        self.assertTrue(result.ok)
        tool = self.tool() if self.submission.tool_id else Tool.objects.get(name="SuperAMR")
        self.assertEqual((tool.approval_status, tool.rejection_reason), ("rejected", "Moved to resources."))
        resource = self.submission.resource
        self.assertIsNone(self.submission.tool_id)
        self.assertEqual((resource.title, resource.description, resource.link, resource.link_text),
                         ("SuperAMR", tool.description, tool.url, "Visit SuperAMR"))
        self.assertEqual((resource.approval_status, resource.is_active, resource.category_id),
                         ("approved", True, 9201))
        self.assertEqual(resource.suggested_by_name, "Ada L.")
        self.assertEqual(self.submission.status, "accepted_as_resource")
        self.assertIn(f"https://amrx.test/resources/item/{resource.pk}/", mail.outbox[-1].body)
        self.assertNotIn("added when you confirm", mail.outbox[-1].body)

    def resource_category(self):
        from resources.models import ResourceCategory
        return ResourceCategory.objects.get(pk=9201)

    def test_each_rejection(self):
        wording = {
            D.R1: "This item is already listed in AMRx Hub: https://amrx.test/tools/tool/9101/",
            D.R2: "does not have a primary application or relevance to antimicrobial resistance",
            D.R3: "We could not open the link or file you provided (https://t2.example.org/)",
            D.R4: "requires coding or programming knowledge",
            D.R5: "does not run an analysis",
            D.R6: "the ESKAPE pathogens and Mycobacterium tuberculosis",
        }
        for n, (code, text) in enumerate(wording.items()):
            with self.subTest(code=code):
                self.client.force_login(self.user)
                submission = self.submitted(name=f"Tool {n}", url=f"https://t{n}.example.org/")
                link = "https://amrx.test/tools/tool/9101/" if code == D.R1 else ""
                self.decide(code, submission, duplicate_link=link)
                tool = Tool.objects.get(pk=submission.tool_id)
                self.assertEqual(tool.approval_status, "rejected")
                self.assertTrue(tool.rejection_reason.startswith(f"{code}. "))
                self.assertEqual(submission.status, "rejected")
                body = mail.outbox[-1].body
                self.assertIn(text, body)
                self.assertIn("you are welcome to send us a new suggestion: https://amrx.test/suggest/", body)

    def test_r7_for_resources_only(self):
        self.client.force_login(self.user)
        resource_submission = self.submitted("resource")
        codes = dict(decisions.outcomes_for(resource_submission))
        self.assertIn(D.R7, codes)
        self.assertNotIn(D.A2, codes)
        self.assertNotIn(D.R4, codes)
        self.assertNotIn(D.R7, dict(decisions.outcomes_for(self.submission)))
        self.decide(D.R7, resource_submission)
        self.assertIn("does not match a focus area of our Resources directory", mail.outbox[-1].body)
        self.assertEqual(ResourceItem.objects.get(pk=resource_submission.resource_id).approval_status, "rejected")

    def test_r8_then_edit_then_back_to_the_reviewer(self):
        from . import submissions as workflow
        workflow.start_review(self.reviewer, self.submission)
        self.decide(D.R8, missing_details="the current version and the licence")
        self.assertEqual(self.submission.status, "info_requested")
        self.assertEqual(self.tool().approval_status, "pending")
        self.assertIn("We need a little more information to review SuperAMR: the current version and the licence. "
                      "Please reply within 14 days", mail.outbox[-1].body)
        self.assertEqual(mail.outbox[-1].subject, "More information needed: SuperAMR")

        self.client.force_login(self.user)
        self.client.post(reverse("feedback:submission_edit", args=[self.submission.pk]),
                         tool_data(version="2.0", credit_wanted="on", credit_name="Ada L."))
        self.client.post(reverse("feedback:submission_send_back", args=[self.submission.pk]))
        self.submission.refresh_from_db()
        self.assertEqual((self.submission.status, self.submission.reviewer), ("in_review", self.reviewer))
        self.assertEqual(self.tool().version, "2.0")
        self.assertTrue(self.decide(D.A1).ok)

    def test_spam_deletes_the_record_and_sends_nothing(self):
        tool_pk = self.submission.tool_id
        result = self.decide(D.SPAM)
        self.assertTrue(result.ok)
        self.assertFalse(Tool.objects.filter(pk=tool_pk).exists())
        self.assertEqual((self.submission.status, self.submission.tool_id, self.submission.decision_email_sent),
                         ("spam", None, None))
        self.assertEqual(self.submission.name, "SuperAMR")  # from the revision
        self.assertEqual(len(mail.outbox), 0)

    def test_decision_is_conditional_on_the_status(self):
        stale_status = self.submission.status
        Submission.objects.filter(pk=self.submission.pk).update(status="withdrawn")
        result = decisions.decide(self.submission, self.reviewer, D.A1, stale_status, subject="s", body="b")
        self.assertFalse(result.ok)
        self.assertIn("changed in the meantime", result.message)
        self.assertEqual(self.tool().approval_status, "pending")
        self.assertEqual(len(mail.outbox), 0)

    def test_nobody_decides_their_own_submission(self):
        result = decisions.decide(self.submission, self.user, D.A1, "submitted", subject="s", body="b")
        self.assertFalse(result.ok)
        self.assertEqual(self.tool().approval_status, "pending")

    def test_failed_email_keeps_the_decision_and_can_be_resent(self):
        with mock.patch("main.mail.EmailMultiAlternatives.send", side_effect=OSError("down")):
            result = self.decide(D.A1)
        self.assertTrue(result.ok)
        self.assertFalse(result.email_sent)
        self.assertEqual(self.tool().approval_status, "approved")
        self.assertIs(self.submission.decision_email_sent, False)
        page = self.client.get(reverse("admin:feedback_submission_change", args=[self.submission.pk]))
        self.assertContains(page, "Resend the decision email")
        self.client.post(reverse("admin:feedback_submission_resend", args=[self.submission.pk]))
        self.submission.refresh_from_db()
        self.assertIs(self.submission.decision_email_sent, True)
        self.assertIn("meets our inclusion criteria", mail.outbox[-1].body)


class DecidePageTests(DecisionTestCase):
    def url(self):
        return reverse("admin:feedback_submission_decide", args=[self.submission.pk])

    def test_choose_edit_preview_confirm(self):
        page = self.client.get(self.url())
        self.assertContains(page, "A1. Accepted")
        self.assertNotContains(page, "R7. Resource outside scope")
        step = {"outcome": "A1", "expected_status": "submitted", "stage": "choose"}
        edit = self.client.post(self.url(), step)
        self.assertContains(edit, "meets our inclusion criteria")
        edited = {**step, "stage": "edit", "subject": "Good news", "body": "Edited message for Ada."}
        preview = self.client.post(self.url(), edited)
        self.assertContains(preview, "Edited message for Ada.")
        self.assertContains(preview, "Confirm and send")
        self.assertEqual(len(mail.outbox), 0)
        self.client.post(self.url(), {**edited, "stage": "confirm"})
        self.submission.refresh_from_db()
        self.assertEqual(self.submission.status, "accepted")
        self.assertEqual((mail.outbox[-1].subject, mail.outbox[-1].body), ("Good news", "Edited message for Ada."))

    def test_required_details(self):
        for code, field in (("A2", "resource_category"), ("R1", "duplicate_link"), ("R8", "missing_details")):
            with self.subTest(code=code):
                response = self.client.post(self.url(), {"outcome": code, "expected_status": "submitted",
                                                         "stage": "choose"})
                self.assertIn(field, response.context["form"].errors)

    def test_own_submission_refused(self):
        self.client.force_login(self.make_staff("boss@example.com"))
        own = self.submitted(name="Boss tool", url="https://boss.example.org/")
        response = self.client.get(reverse("admin:feedback_submission_decide", args=[own.pk]), follow=True)
        self.assertContains(response, "please pass it to another editor")

    def test_record_admin_links_to_decide(self):
        page = self.client.get(reverse("admin:tools_tool_change", args=[self.submission.tool_id]))
        self.assertContains(page, self.url())


class BadgeTests(DecisionTestCase):
    def test_badge_only_with_consent(self):
        self.decide(D.A1)
        detail = self.client.get(reverse("tools:tool_detail", args=[self.submission.tool_id]))
        self.assertContains(detail, "Suggested by Ada L.")
        self.assertNotContains(detail, "ada@example.com")
        api = self.client.get(reverse("api:tool-detail", args=[self.tool().slug])).json()
        self.assertEqual(api["suggested_by_name"], "Ada L.")
        self.assertNotIn("ada@example.com", str(api))
        self.assertEqual(self.client.get(reverse("api:tool-detail", args=["resfinder"])).json()["suggested_by_name"],
                         "")
        self.assertNotContains(self.client.get(reverse("tools:tool_detail", args=[9101])), "Suggested by")

    def test_badge_on_resource_listing_and_page(self):
        self.client.force_login(self.user)
        resource_submission = self.submitted("resource", credit_wanted="on", credit_name="Ada L.")
        self.client.force_login(self.reviewer)
        self.decide(D.A1, resource_submission)
        self.assertContains(self.client.get(reverse("resources:category_resources", args=[9201])), "Suggested by Ada L.")
        self.assertContains(self.client.get(reverse("resources:resource_detail", args=[resource_submission.resource_id])),
                            "Suggested by Ada L.")

    def test_removing_credit_removes_the_badge(self):
        self.decide(D.A1)
        self.client.force_login(self.user)
        self.client.post(reverse("feedback:submission_remove_credit", args=[self.submission.pk]))
        self.assertEqual((self.tool().suggested_by_name, self.tool().suggested_by_user), ("", None))
        self.assertNotContains(self.client.get(reverse("tools:tool_detail", args=[self.submission.tool_id])),
                               "Suggested by")

    def test_deleting_the_account_removes_the_badge(self):
        self.decide(D.A1)
        self.user.delete()
        self.assertEqual((self.tool().suggested_by_name, self.tool().suggested_by_user), ("", None))
        self.submission.refresh_from_db()
        self.assertEqual((self.submission.credit_name, self.submission.submitter), ("", None))

    def test_email_address_refused_as_credit_name(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("feedback:suggest_form", args=["tool"]),
                                    tool_data(name="X", url="https://x.example.org/", credit_wanted="on",
                                              credit_name="ada@example.com"))
        self.assertIn("credit_name", response.context["form"].errors)


@override_settings(SUBMISSIONS_INBOX_EMAIL="inbox@example.org")
class HousekeepingTests(DecisionTestCase):
    def setUp(self):
        super().setUp()
        self.decide(D.R8, missing_details="a working link")
        self.asked = self.submission.info_requested_at
        mail.outbox.clear()

    def run_on_day(self, days):
        with mock.patch("feedback.housekeeping.timezone.now", return_value=self.asked + timedelta(days=days)):
            call_command("process_submissions", stdout=StringIO())
        self.submission.refresh_from_db()

    def test_nothing_before_day_10(self):
        self.run_on_day(9)
        self.assertEqual(len(mail.outbox), 0)
        self.assertIsNone(self.submission.reminder_sent_at)

    def test_day_10_reminder_once(self):
        self.run_on_day(10)
        self.run_on_day(11)
        self.assertEqual(len(mail.outbox), 1)
        reminder = mail.outbox[0]
        self.assertEqual(reminder.subject, "Reminder: more information needed for SuperAMR")
        self.assertIn("a working link", reminder.body)
        self.assertEqual(reminder.reply_to, ["inbox@example.org"])
        self.assertEqual(self.submission.status, "info_requested")

    def test_day_14_closes(self):
        self.run_on_day(14)
        self.assertEqual((self.submission.status, self.submission.decision_code), ("closed", "closed"))
        tool = self.tool()
        self.assertEqual((tool.approval_status, tool.rejection_reason),
                         ("rejected", "Closed: no reply within 14 days."))
        self.assertEqual(mail.outbox[-1].subject, "Your suggestion has been closed: SuperAMR")
        self.assertIn("you are welcome to send a new suggestion", mail.outbox[-1].body)
        self.assertTrue(LogEntry.objects.filter(user__email=housekeeping.SYSTEM_EMAIL).exists())
        self.run_on_day(15)
        self.assertEqual(len(mail.outbox), 1)

    def test_a_resubmission_is_not_closed(self):
        self.client.force_login(self.user)
        self.client.post(reverse("feedback:submission_send_back", args=[self.submission.pk]))
        self.run_on_day(20)
        self.assertEqual(self.submission.status, "in_review")
        self.assertEqual(len(mail.outbox), 1)  # only the "sent back" email to the reviewer

    @mock.patch("linkcheck.runner.check_urls", return_value={})  # the weekly link check: no network
    def test_run_daily_jobs_runs_it(self, _check_urls):
        with mock.patch("feedback.housekeeping.timezone.now", return_value=self.asked + timedelta(days=14)):
            out = StringIO()
            call_command("run_daily_jobs", stdout=out)
        self.submission.refresh_from_db()
        self.assertEqual(self.submission.status, "closed")
        self.assertIn("Daily jobs finished.", out.getvalue())

    @mock.patch("linkcheck.runner.check_urls", return_value={})
    def test_run_daily_jobs_reports_a_failure(self, _check_urls):
        with mock.patch("feedback.management.commands.process_submissions.process", side_effect=RuntimeError("boom")):
            with self.assertRaises(CommandError):
                call_command("run_daily_jobs", stdout=StringIO())



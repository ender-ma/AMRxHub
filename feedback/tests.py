import json
import time

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache, caches
from django.test import TestCase, override_settings
from django.urls import reverse

from tools.models import Tool

from .antispam import started_token
from .models import ListingFlag

User = get_user_model()


def old_token():
    return started_token(at=time.time() - 10)


class FlagTestCase(TestCase):
    fixtures = ["test_catalog"]  # tools 9101 (approved), 9103 (pending); resource 9301

    def setUp(self):
        cache.clear()
        caches["shared"].clear()
        self.user = User.objects.create_user(email="flagger@example.com", password="pw-12345678")
        self.client.force_login(self.user)

    def url(self, kind="tool", pk=9101):
        return reverse("feedback:flag_listing", args=[kind, pk])

    def data(self, **overrides):
        return {"reason": "broken_link", "comment": "The link returns 404.", "website": "", "started": old_token(),
                **overrides}

    def post_modal(self, kind="tool", pk=9101, **overrides):
        return self.client.post(self.url(kind, pk), self.data(**overrides), HTTP_ACCEPT="application/json")

    def forget_cooldown(self, user=None):
        caches["shared"].delete(f"tool-flag-cooldown:{(user or self.user).pk}")


class FlagButtonTests(FlagTestCase):
    def test_button_on_tool_detail_page(self):
        response = self.client.get(reverse("tools:tool_detail", args=[9101]))
        self.assertContains(response, 'class="flag-fab js-flag-open"')
        self.assertContains(response, 'aria-label="Flag this listing"')
        self.assertContains(response, f'href="{self.url()}"')
        self.assertContains(response, 'id="flag-dialog"')

    def test_button_on_resource_detail_page(self):
        response = self.client.get(reverse("resources:resource_detail", args=[9301]))
        self.assertContains(response, f'href="{self.url("resource", 9301)}"')

    def test_guests_get_a_link_but_no_modal(self):
        self.client.logout()
        response = self.client.get(reverse("tools:tool_detail", args=[9101]))
        self.assertContains(response, 'class="flag-fab js-flag-open"')
        self.assertNotContains(response, 'id="flag-dialog"')

    def test_not_a_floating_button_elsewhere(self):
        for url in (reverse("tools:tools_home"), reverse("about"), reverse("tools:category_tools", args=[9002])):
            with self.subTest(url=url):
                self.assertNotContains(self.client.get(url), "flag-fab")

    def test_category_cards_open_the_same_modal(self):
        response = self.client.get(reverse("tools:category_tools", args=[9002]))
        self.assertContains(response, 'id="flag-dialog"')
        self.assertContains(response, f'href="{self.url()}" class="tool-flag-btn js-flag-open"')

    def test_button_knows_about_an_open_flag(self):
        self.post_modal()
        response = self.client.get(reverse("tools:tool_detail", args=[9101]))
        self.assertContains(response, 'data-flagged="true"')


@override_settings(TOOL_FLAG_EMAIL="flags@example.com", SITE_BASE_URL="https://amrx.test")
class FlagSubmissionTests(FlagTestCase):
    def test_modal_submission_creates_flag_and_emails_staff(self):
        response = self.post_modal()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["success"])
        flag = ListingFlag.objects.get()
        self.assertEqual((flag.tool_id, flag.user, flag.reason, flag.status), (9101, self.user, "broken_link", "open"))
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.to, ["flags@example.com"])
        self.assertEqual(email.subject, "Tool flagged: ResFinder")
        self.assertIn("Flagged by: flagger@example.com", email.body)
        self.assertIn("Reason: Broken link", email.body)
        self.assertIn("The link returns 404.", email.body)
        self.assertIn(f"https://amrx.test/admin/feedback/listingflag/{flag.pk}/change/", email.body)

    def test_resource_can_be_flagged(self):
        self.assertEqual(self.post_modal("resource", 9301, reason="wrong_info").status_code, 200)
        self.assertEqual(ListingFlag.objects.get().resource_id, 9301)
        self.assertEqual(mail.outbox[0].subject, "Resource flagged: GLASS Report")

    @override_settings(TOOL_FLAG_EMAIL="")
    def test_no_email_without_tool_flag_email(self):
        self.assertEqual(self.post_modal().status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_form_post_without_javascript_redirects_with_message(self):
        response = self.client.post(self.url(), self.data(), follow=True)
        self.assertRedirects(response, reverse("tools:tool_detail", args=[9101]))
        self.assertContains(response, "We&#x27;ve received your flag")
        self.assertEqual(ListingFlag.objects.count(), 1)

    def test_flag_page_shows_the_form(self):
        response = self.client.get(self.url())
        self.assertContains(response, 'name="reason"', count=5)
        self.assertContains(response, 'name="website"')
        self.assertContains(response, 'maxlength="1000"')

    def test_reason_is_required_and_comment_limited(self):
        response = self.post_modal(reason="")
        self.assertEqual(response.status_code, 400)
        self.assertIn("reason", response.json()["errors"])
        self.forget_cooldown()
        response = self.post_modal(comment="x" * 1001)
        self.assertEqual(response.status_code, 400)
        self.assertIn("comment", response.json()["errors"])
        self.assertFalse(ListingFlag.objects.exists())

    def test_invalid_form_page_keeps_what_was_typed(self):
        response = self.client.post(self.url(), self.data(reason="", comment="Kept text"))
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "Kept text", status_code=400)
        self.assertContains(response, "Please choose a reason.", status_code=400)

    def test_honeypot_rejected(self):
        response = self.post_modal(website="http://spam.example")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(ListingFlag.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_too_fast_rejected(self):
        response = self.post_modal(started=started_token())
        self.assertEqual(response.status_code, 400)
        self.assertFalse(ListingFlag.objects.exists())

    def test_missing_or_forged_token_rejected(self):
        for token in ("", "forged"):
            with self.subTest(token=token):
                self.assertEqual(self.post_modal(started=token).status_code, 400)
        self.assertFalse(ListingFlag.objects.exists())

    def test_second_open_flag_on_same_listing_blocked(self):
        self.post_modal()
        self.forget_cooldown()
        response = self.post_modal(reason="other")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["message"], "You've already flagged this listing. Thank you.")
        self.assertEqual(ListingFlag.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_can_flag_again_once_resolved(self):
        self.post_modal()
        ListingFlag.objects.update(status="resolved")
        self.forget_cooldown()
        self.assertEqual(self.post_modal().status_code, 200)

    def test_thirty_second_cooldown_kept(self):
        self.post_modal()
        self.assertEqual(self.post_modal("resource", 9301).status_code, 429)

    def test_rate_limited_per_user(self):
        listings = [("tool", 9101), ("tool", 9102), ("resource", 9301)]
        for kind, pk in listings:
            self.forget_cooldown()
            self.assertEqual(self.post_modal(kind, pk).status_code, 200)
        for _ in range(2):  # resolve and repeat, to reach 5 in the hour
            ListingFlag.objects.update(status="resolved")
            self.forget_cooldown()
            self.assertEqual(self.post_modal().status_code, 200)
        ListingFlag.objects.update(status="resolved")
        self.forget_cooldown()
        response = self.post_modal()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(ListingFlag.objects.count(), 5)

    def test_rate_limited_per_ip_using_x_real_ip(self):
        for n in range(5):
            user = User.objects.create_user(email=f"user{n}@example.com", password="pw-12345678")
            self.client.force_login(user)
            response = self.client.post(self.url(), self.data(), HTTP_ACCEPT="application/json",
                                        HTTP_X_REAL_IP="203.0.113.5", HTTP_X_FORWARDED_FOR=f"10.0.0.{n}")
            self.assertEqual(response.status_code, 200)
        self.client.force_login(User.objects.create_user(email="sixth@example.com", password="pw-12345678"))
        blocked = self.client.post(self.url(), self.data(), HTTP_ACCEPT="application/json",
                                   HTTP_X_REAL_IP="203.0.113.5")
        self.assertEqual(blocked.status_code, 429)
        other_ip = self.client.post(self.url("resource", 9301), self.data(), HTTP_ACCEPT="application/json",
                                    HTTP_X_REAL_IP="203.0.113.6")
        self.assertEqual(other_ip.status_code, 200)

    def test_only_public_listings_can_be_flagged(self):
        self.assertEqual(self.post_modal("tool", 9103).status_code, 404)  # pending
        self.assertEqual(self.post_modal("tool", 9104).status_code, 404)  # inactive
        self.assertEqual(self.client.get(self.url("other", 1)).status_code, 404)

    def test_reporter_email_never_shown_on_public_pages(self):
        self.post_modal()
        self.client.logout()
        for url in (reverse("tools:tool_detail", args=[9101]), reverse("tools:category_tools", args=[9002])):
            with self.subTest(url=url):
                self.assertNotContains(self.client.get(url), "flagger@example.com")


class GuestFlagTests(FlagTestCase):
    def setUp(self):
        super().setUp()
        self.client.logout()

    def test_guests_are_sent_to_sign_in_and_back(self):
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 302)
        response = self.client.get(response["Location"])
        self.assertRedirects(response, reverse("authentication:login") + f"?next={self.url().replace('/', '%2F')}",
                             fetch_redirect_response=False)

    def test_guests_cannot_flag(self):
        response = self.client.post(self.url(), self.data(), HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 302)
        self.assertFalse(ListingFlag.objects.exists())


class FlagAdminTests(FlagTestCase):
    def test_mark_resolved_action_and_filters(self):
        self.post_modal()
        staff = User.objects.create_superuser(email="curator@example.com", password="pw-12345678")
        self.client.force_login(staff)
        changelist = reverse("admin:feedback_listingflag_changelist")
        self.assertContains(self.client.get(changelist + "?status__exact=open&reason__exact=broken_link"), "ResFinder")
        flag = ListingFlag.objects.get()
        self.client.post(changelist, {"action": "mark_resolved", "_selected_action": [flag.pk]})
        flag.refresh_from_db()
        self.assertEqual((flag.status, flag.resolved_by), ("resolved", staff))
        self.assertIsNotNone(flag.resolved_at)


class SignInNextTests(TestCase):
    def test_login_url_keeps_a_safe_next(self):
        response = self.client.get(reverse("authentication:auth_page") + "?next=/flag/tool/1/")
        self.assertRedirects(response, reverse("authentication:login") + "?next=%2Fflag%2Ftool%2F1%2F",
                             fetch_redirect_response=False)
        response = self.client.get(reverse("authentication:auth_page") + "?next=https://evil.example/")
        self.assertRedirects(response, reverse("authentication:login"), fetch_redirect_response=False)

    def test_login_and_google_buttons_carry_next(self):
        response = self.client.get(reverse("authentication:login") + "?next=/flag/tool/1/")
        self.assertContains(response, 'name="next" value="/flag/tool/1/"')
        self.assertContains(response, "next=%2Fflag%2Ftool%2F1%2F")


class OriginalEndpointTests(FlagTestCase):
    """POST /api/flag-tool keeps working for JSON callers."""

    def post(self, data):
        return self.client.post(reverse("flag_tool"), json.dumps(data), content_type="application/json")

    @override_settings(TOOL_FLAG_EMAIL="flags@example.com")
    def test_free_text_reason_is_kept_as_comment(self):
        response = self.post({"tool_id": 9101, "reason": "The site is down", "started": old_token()})
        self.assertTrue(response.json()["success"])
        flag = ListingFlag.objects.get()
        self.assertEqual((flag.reason, flag.comment), ("other", "The site is down"))

    def test_resource_id_and_bad_ids(self):
        self.assertEqual(self.post({"resource_id": 9301, "reason": "duplicate", "started": old_token()}).status_code, 200)
        self.assertEqual(self.post({"tool_id": "abc", "reason": "other", "started": old_token()}).status_code, 404)
        self.assertEqual(self.post(["not", "a", "dict"]).status_code, 400)

    def test_listing_must_be_public(self):
        self.assertEqual(self.post({"tool_id": 9103, "reason": "other", "started": old_token()}).status_code, 404)
        self.assertTrue(Tool.objects.filter(pk=9103).exists())

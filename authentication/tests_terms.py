from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase
from django.urls import reverse

from profil.models import UserProfile

from .adapters import CustomSocialAccountAdapter

User = get_user_model()


class TermsAcceptanceTests(TestCase):
    def test_email_signup_records_terms_version(self):
        self.client.post(reverse('authentication:register'), {
            'email': 'new@example.com', 'password': 'NewPassword123!', 'confirm_password': 'NewPassword123!',
            'first_name': 'New', 'last_name': 'User',
        })
        user = User.objects.get(email='new@example.com')
        self.assertEqual(user.terms_version, settings.LEGAL_TERMS_VERSION)
        self.assertEqual(user.terms_version, '0.6')
        self.assertIsNotNone(user.terms_accepted_at)

    def test_google_signup_records_terms_version(self):
        request = RequestFactory().get('/accounts/google/login/callback/')
        from django.contrib.sessions.middleware import SessionMiddleware
        SessionMiddleware(lambda r: None).process_request(request)
        user = User(email='g@example.com')
        sociallogin = SocialLogin(
            user=user,
            account=SocialAccount(provider='google', uid='g1', extra_data={'given_name': 'G', 'family_name': 'User'}),
            email_addresses=[EmailAddress(email='g@example.com', verified=True, primary=True)],
        )
        saved = CustomSocialAccountAdapter(request).save_user(request, sociallogin)
        saved.refresh_from_db()
        self.assertEqual(saved.terms_version, '0.6')
        self.assertIsNotNone(saved.terms_accepted_at)

    def test_notice_replaces_checkbox(self):
        notice = 'By creating an account you agree to the'
        signup = self.client.get(reverse('authentication:signup'))
        self.assertContains(signup, notice, count=2)
        self.assertNotContains(signup, 'type="checkbox" id="terms"')
        self.assertContains(signup, f'href="{reverse("authentication:terms")}">Terms of Use</a>')
        self.assertContains(signup, f'href="{reverse("privacy_policy")}">Privacy Policy</a>')
        self.assertContains(self.client.get(reverse('authentication:login')), notice)


class ResearchUpdatesOptInTests(TestCase):
    def test_new_profiles_are_opted_out(self):
        user = User.objects.create_user(email='u@example.com', password='pw-12345678')
        profile, _ = UserProfile.objects.get_or_create(user=user)
        self.assertFalse(profile.receive_research_updates)

    def test_label(self):
        from profil.forms import AccountSettingsForm
        self.assertEqual(
            AccountSettingsForm().fields['receive_research_updates'].label,
            'Send me occasional research updates by email. You can unsubscribe at any time.',
        )


class RemovedProfileActionTests(TestCase):
    def test_stub_routes_are_gone_and_delete_button_points_to_auth(self):
        user = User.objects.create_user(email='u@example.com', password='pw-12345678')
        self.client.force_login(user)
        for path in ('/profile/delete-account/', '/profile/transfer-account/', '/profile/change-password/'):
            with self.subTest(path=path):
                self.assertEqual(self.client.post(path).status_code, 404)
        response = self.client.get(reverse('profil:profile'))
        self.assertContains(response, f'href="{reverse("authentication:delete_account")}"')
        self.assertNotContains(response, 'transferAccount')

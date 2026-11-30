"""Phase 1 security behaviour: removed endpoints, lockouts, rate limits,
Google sign-in takeover protection and generic error messages."""
import importlib
import os
import subprocess
import sys
from unittest import mock

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount, SocialLogin, SocialToken, SocialApp
from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import RequestFactory, TestCase
from django.urls import reverse

from .adapters import CustomSocialAccountAdapter

User = get_user_model()
PASSWORD = 'TestPassword123!'


class RemovedEndpointTests(TestCase):
    def test_debug_and_leftover_endpoints_are_gone(self):
        staff = User.objects.create_user(email='staff@example.com', password=PASSWORD, is_staff=True)
        self.client.force_login(staff)
        for path in ('/auth/debug/', '/auth/test-email/', '/auth/check-email/?email=a@b.com', '/auth/google/login/'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_signup_page_only_renders(self):
        self.assertEqual(self.client.get(reverse('authentication:signup')).status_code, 200)
        response = self.client.post(reverse('authentication:signup'), {
            'email': 'x@example.com', 'password1': PASSWORD, 'password2': PASSWORD,
            'first_name': 'X', 'last_name': 'Y',
        })
        self.assertEqual(response.status_code, 405)
        self.assertFalse(User.objects.filter(email='x@example.com').exists())


class SettingsTests(TestCase):
    def test_production_refuses_to_start_in_debug_mode(self):
        env = {**os.environ, 'ENVIRONMENT': 'production', 'DEBUG': 'True', 'SECRET_KEY': 'x',
               'DATABASE_URL': 'sqlite:///unused.sqlite3', 'DJANGO_SETTINGS_MODULE': 'main.settings'}
        result = subprocess.run(
            [sys.executable, '-c', 'import django; django.setup()'],
            cwd=settings.BASE_DIR, env=env, capture_output=True, text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('DEBUG must be False', result.stderr)

    def test_security_settings(self):
        self.assertEqual(settings.SECURE_REFERRER_POLICY, 'strict-origin-when-cross-origin')
        self.assertFalse(settings.SOCIALACCOUNT_STORE_TOKENS)
        self.assertFalse(settings.SOCIALACCOUNT_LOGIN_ON_GET)
        min_length = next(v for v in settings.AUTH_PASSWORD_VALIDATORS if v['NAME'].endswith('MinimumLengthValidator'))
        self.assertEqual(min_length['OPTIONS']['min_length'], 8)
        self.assertEqual(settings.TRUSTED_PROXY_COUNT, 1)

    def test_referrer_policy_header(self):
        response = self.client.get(reverse('authentication:login'))
        self.assertEqual(response['Referrer-Policy'], 'strict-origin-when-cross-origin')

    def test_admin_url_comes_from_setting(self):
        self.assertEqual(reverse('admin:index'), '/' + settings.ADMIN_URL)

    def test_social_token_migration_deletes_tokens(self):
        user = User.objects.create_user(email='g@example.com', password=PASSWORD)
        app = SocialApp.objects.create(provider='google', name='Google', client_id='id', secret='s')
        account = SocialAccount.objects.create(user=user, provider='google', uid='1')
        SocialToken.objects.create(app=app, account=account, token='t')
        migration = importlib.import_module('authentication.migrations.0004_delete_social_tokens')
        migration.delete_social_tokens(apps, None)
        self.assertFalse(SocialToken.objects.exists())


class LoginLockoutTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email='member@example.com', password=PASSWORD)

    def post(self, password, ip='1.2.3.4', url_name='authentication:login', email='member@example.com'):
        return self.client.post(reverse(url_name), {'email': email, 'password': password}, REMOTE_ADDR=ip)

    def test_sixth_attempt_is_refused_even_with_correct_password(self):
        for _ in range(5):
            self.post('wrong-password')
        response = self.post(PASSWORD)
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, 'Too many sign-in attempts', status_code=429)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_lockout_is_per_email_and_ip_and_covers_login_submit(self):
        for _ in range(5):
            self.post('wrong-password', url_name='authentication:login_submit', email='MEMBER@example.com')
        self.assertEqual(self.post(PASSWORD, url_name='authentication:login_submit').status_code, 429)
        # Same email from another address still works
        response = self.post(PASSWORD, ip='5.6.7.8')
        self.assertEqual(response.status_code, 302)

    def test_successful_login_resets_the_count(self):
        for _ in range(4):
            self.post('wrong-password')
        self.assertEqual(self.post(PASSWORD).status_code, 302)
        self.client.logout()
        for _ in range(4):
            self.post('wrong-password')
        self.assertEqual(self.post(PASSWORD).status_code, 302)


class SignupTests(TestCase):
    def data(self, email='new@example.com', password='NewPassword123!'):
        return {'email': email, 'password': password, 'confirm_password': password,
                'first_name': 'New', 'last_name': 'User'}

    def test_password_validators_run_on_signup(self):
        response = self.client.post(reverse('authentication:register'), self.data(password='Ab1defg'))
        self.assertFalse(User.objects.filter(email='new@example.com').exists())
        self.assertContains(response, 'at least 8 characters')

    def test_signup_succeeds_when_email_cannot_be_sent(self):
        with mock.patch('authentication.views.send_mail_with_short_timeout', side_effect=OSError('smtp down')):
            response = self.client.post(reverse('authentication:register'), self.data())
        self.assertRedirects(response, reverse('home'), fetch_redirect_response=False)
        self.assertTrue(User.objects.filter(email='new@example.com').exists())

    def test_signup_is_limited_to_five_per_hour_per_ip(self):
        for i in range(5):
            self.client.post(reverse('authentication:register'), self.data(email=f'u{i}@example.com'), REMOTE_ADDR='7.7.7.7')
            self.client.logout()
        response = self.client.post(reverse('authentication:register'), self.data(email='u5@example.com'), REMOTE_ADDR='7.7.7.7')
        self.assertEqual(response.status_code, 429)
        self.assertFalse(User.objects.filter(email='u5@example.com').exists())
        self.assertEqual(User.objects.count(), 5)


class PasswordResetLimitTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email='member@example.com', password=PASSWORD)

    def request_reset(self, email='member@example.com', ip='1.2.3.4'):
        return self.client.post(reverse('authentication:password_reset'), {'email': email}, REMOTE_ADDR=ip, follow=True)

    def test_three_per_hour_per_email(self):
        for i in range(4):
            response = self.request_reset(ip=f'1.2.3.{i}')
            self.assertRedirects(response, reverse('authentication:password_reset_done'))
            self.assertContains(response, 'if an account exists with the email you entered')
        self.assertEqual(len(mail.outbox), 3)

    def test_three_per_hour_per_ip(self):
        for email in ('a@example.com', 'b@example.com', 'c@example.com'):
            self.request_reset(email=email)
        response = self.request_reset()
        self.assertRedirects(response, reverse('authentication:password_reset_done'))
        self.assertContains(response, 'if an account exists with the email you entered')
        self.assertEqual(len(mail.outbox), 0)


class GoogleTakeoverTests(TestCase):
    def google_login_for(self, user, verified=True):
        account = SocialAccount(provider='google', uid='google-uid-1', extra_data={})
        return SocialLogin(
            user=user, account=account,
            email_addresses=[EmailAddress(email=user.email, verified=verified, primary=True)],
        )

    def run_hook(self, sociallogin):
        request = RequestFactory().get('/accounts/google/login/callback/')
        CustomSocialAccountAdapter(request).pre_social_login(request, sociallogin)

    def test_unverified_local_password_is_wiped(self):
        user = User.objects.create_user(email='victim@example.com', password=PASSWORD)
        self.run_hook(self.google_login_for(user))
        user.refresh_from_db()
        self.assertFalse(user.has_usable_password())
        self.assertTrue(user.is_email_verified)

    def test_verified_local_password_is_kept(self):
        user = User.objects.create_user(email='owner@example.com', password=PASSWORD, is_email_verified=True)
        self.run_hook(self.google_login_for(user))
        user.refresh_from_db()
        self.assertTrue(user.check_password(PASSWORD))
        # allauth checks this record before its own password wipe
        self.assertTrue(EmailAddress.objects.get(user=user).verified)

    def test_unverified_google_email_changes_nothing(self):
        user = User.objects.create_user(email='victim@example.com', password=PASSWORD)
        self.run_hook(self.google_login_for(user, verified=False))
        user.refresh_from_db()
        self.assertTrue(user.check_password(PASSWORD))
        self.assertFalse(user.is_email_verified)


class GenericErrorMessageTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email='member@example.com', password=PASSWORD)
        self.client.force_login(self.user)

    def test_delete_account_error_hides_exception_text(self):
        with mock.patch.object(User, 'delete', side_effect=RuntimeError('secret detail')):
            response = self.client.post(reverse('authentication:delete_account'),
                                        {'confirmation': 'delete my account'}, follow=True)
        self.assertNotContains(response, 'secret detail')
        self.assertContains(response, 'We could not delete your account')

    def test_profile_error_hides_exception_text(self):
        with mock.patch('profil.views.ResearchInterest.objects.all', side_effect=RuntimeError('secret detail')):
            response = self.client.get(reverse('profil:profile'), follow=True)
        self.assertNotContains(response, 'secret detail')
        self.assertContains(response, "couldn&#x27;t load your profile")

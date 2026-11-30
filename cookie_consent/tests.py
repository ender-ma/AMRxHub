import json
import uuid

from django.test import TestCase, override_settings
from django.urls import reverse

from .models import ConsentRecord

UMAMI = dict(UMAMI_WEBSITE_ID='b75272af-3a89-407e-a48a-e776fa875521', UMAMI_SCRIPT_URL='https://cloud.umami.is/script.js')


class ConsentEndpointTests(TestCase):
    def post(self, data, client=None, **extra):
        return (client or self.client).post(
            reverse('cookie_consent:record'), json.dumps(data), content_type='application/json', **extra)

    def test_stores_a_record_without_ip_or_user(self):
        consent_id = uuid.uuid4()
        response = self.post({'consent_id': str(consent_id), 'analytics': True, 'action': 'accept_all'},
                             REMOTE_ADDR='1.2.3.4', HTTP_USER_AGENT='Mozilla/5.0')
        self.assertEqual(response.status_code, 201)
        record = ConsentRecord.objects.get()
        self.assertEqual(record.consent_id, consent_id)
        self.assertTrue(record.analytics)
        self.assertEqual(record.policy_version, '1.0')
        field_names = {f.name for f in ConsentRecord._meta.get_fields()}
        self.assertEqual(field_names, {'id', 'consent_id', 'analytics', 'policy_version', 'action', 'created_at'})
        self.assertNotIn('1.2.3.4', str(ConsentRecord.objects.values().get()))

    def test_rejects_bad_input(self):
        for data in ({'consent_id': 'nope', 'analytics': False, 'action': 'reject'},
                     {'consent_id': str(uuid.uuid4()), 'analytics': False, 'action': 'sell'},
                     {'consent_id': str(uuid.uuid4()), 'analytics': 'yes', 'action': 'reject'}):
            with self.subTest(data=data):
                self.assertEqual(self.post(data).status_code, 400)
        self.assertFalse(ConsentRecord.objects.exists())

    def test_requires_csrf_token(self):
        from django.test import Client
        client = Client(enforce_csrf_checks=True)
        response = self.post({'consent_id': str(uuid.uuid4()), 'analytics': False, 'action': 'reject'}, client=client)
        self.assertEqual(response.status_code, 403)

    def test_is_rate_limited(self):
        data = {'consent_id': str(uuid.uuid4()), 'analytics': False, 'action': 'reject'}
        for _ in range(60):
            self.post(data)
        self.assertEqual(self.post(data).status_code, 429)
        self.assertEqual(ConsentRecord.objects.count(), 60)


class ConsentDialogTests(TestCase):
    PAGES = ('home', 'privacy_policy', 'cookie_policy', 'authentication:login', 'authentication:signup',
             'authentication:password_reset', 'collaborators', 'affiliations')

    @override_settings(**UMAMI)
    def test_dialog_on_pages_and_umami_never_server_rendered(self):
        for name in self.PAGES:
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertContains(response, 'id="amrx-consent"')
                self.assertContains(response, 'role="dialog"')
                self.assertContains(response, 'aria-modal="true"')
                self.assertContains(response, 'Accept all')
                self.assertContains(response, 'Reject optional')
                self.assertContains(response, 'Customise')
                self.assertContains(response, 'csrfmiddlewaretoken')
                self.assertNotContains(response, 'data-website-id')
                self.assertNotContains(response, '<script defer src="https://cloud.umami.is/script.js"')

    def test_choices_shown_by_default(self):
        response = self.client.get(reverse('home'))
        for text in ('We value your privacy', 'Accept all', 'Reject optional', 'Customise',
                     'Strictly necessary', 'Always on', 'Save my choices'):
            self.assertContains(response, text)
        # The analytics switch starts off
        self.assertContains(response, '<input type="checkbox" id="amrx-consent-analytics" role="switch" data-consent-analytics>')
        self.assertNotContains(response, 'data-website-id')

    @override_settings(UMAMI_WEBSITE_ID='', UMAMI_SCRIPT_URL='')
    def test_informational_notice_without_umami(self):
        response = self.client.get(reverse('home'))
        self.assertContains(response, 'AMRx Hub uses only essential cookies.')
        self.assertContains(response, 'data-consent-acknowledge')
        self.assertNotContains(response, 'Accept all')
        self.assertNotContains(response, 'umami')

    def test_footer_has_cookie_settings_and_policy_links(self):
        response = self.client.get(reverse('home'))
        self.assertContains(response, 'data-cookie-settings')
        for name in ('privacy_policy', 'authentication:terms', 'cookie_policy', 'sponsorship_policy', 'curation_policy'):
            self.assertContains(response, f'href="{reverse(name)}"')

    def test_error_page_has_no_dialog(self):
        response = self.client.get('/no-such-page/')
        self.assertNotContains(response, 'amrx-consent', status_code=404)

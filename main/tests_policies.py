import re
from datetime import timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.cache import caches
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from cookie_consent.models import ConsentRecord
from history.models import History
from notifications.models import Notification, NotificationRead
from tools import tracking

POLICY_PAGES = {
    'privacy_policy': ('/privacy_policy/', 'Privacy &amp; Data Protection Policy', 'Nigeria Data Protection Act 2023'),
    'authentication:terms': ('/auth/terms/', 'Terms of Use', 'These Terms govern your use of AMRx Hub.'),
    'cookie_policy': ('/cookie-policy/', 'Cookie Policy', 'AMRx Hub uses four essential cookies'),
    'sponsorship_policy': ('/sponsorship-policy/', 'Sponsorship and Advertising Policy', 'Sponsorship buys a clearly labelled placement'),
    'curation_policy': ('/curation-policy/', 'Curation and Listing Policy', 'chosen and checked by our curation team'),
}


class PolicyPageTests(TestCase):
    def text(self, response):
        return re.sub(r'<[^>]+>', ' ', response.content.decode())

    def test_pages_render_at_their_urls(self):
        for name, (path, heading, sample) in POLICY_PAGES.items():
            with self.subTest(page=name):
                self.assertEqual(reverse(name), path)
                response = self.client.get(path)
                self.assertContains(response, heading)
                self.assertContains(response, sample)
                self.assertContains(response, 'Version 1.0')
                self.assertNotContains(response, 'Data controller: <b>AMRx Hub</b>')
                self.assertNotIn('[', self.text(response).split('How to cite')[0])

    # .env is loaded during tests too, so pin the values each test relies on
    @override_settings(LEGAL_ENTITY_NAME='Helix Biogen Institute', LEGAL_ADDRESS='', CONTACT_EMAIL='admin@helixbiogeninstitute.org',
                       HOSTING_REGION='', DATABASE_REGION='', ANALYTICS_REGION='', LEGAL_LAST_UPDATED='')
    def test_defaults_when_settings_are_empty(self):
        response = self.client.get(reverse('privacy_policy'))
        self.assertContains(response, 'operated by Helix Biogen Institute, Ogbomoso, Oyo State, Nigeria.')
        self.assertContains(response, 'mailto:admin@helixbiogeninstitute.org')
        self.assertContains(response, '<td>Outside Nigeria</td>', count=3)
        self.assertNotContains(response, 'Last updated')
        self.assertNotContains(self.client.get(reverse('authentication:terms')), 'Institue')

    @override_settings(LEGAL_ADDRESS='1 Test Road', CONTACT_EMAIL='legal@example.org', LEGAL_ENTITY_NAME='Test Institute',
                       HOSTING_REGION='United States', DATABASE_REGION='Germany', ANALYTICS_REGION='European Union',
                       LEGAL_LAST_UPDATED='1 December 2026')
    def test_settings_fill_the_pages(self):
        response = self.client.get(reverse('privacy_policy'))
        self.assertContains(response, 'operated by Test Institute, 1 Test Road, Ogbomoso, Oyo State, Nigeria.')
        self.assertContains(response, 'mailto:legal@example.org')
        self.assertNotContains(response, 'amrtool344')
        for region in ('United States', 'Germany', 'European Union'):
            self.assertContains(response, f'<td>{region}</td>')
        self.assertContains(response, 'Version 1.0 · Last updated: 1 December 2026')

    def test_old_drafting_notes_are_gone(self):
        terms = self.client.get(reverse('authentication:terms'))
        self.assertNotContains(terms, 'Last updated: November 11, 2026')
        self.assertContains(terms, '<table', count=0)
        self.assertContains(self.client.get(reverse('privacy_policy')), '<table class="table">', count=3)

    def test_sitemap_lists_new_pages(self):
        from django.contrib.sites.models import Site
        Site.objects.filter(pk=1).update(domain='amrxhub.helixbiogeninstitute.org')
        Site.objects.clear_cache()
        response = self.client.get(reverse('sitemap'))
        for path in ('/cookie-policy/', '/sponsorship-policy/', '/curation-policy/'):
            self.assertContains(response, f'https://amrxhub.helixbiogeninstitute.org{path}')


class PurgeOldDataTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(email='u@example.com', password='pw-12345678')

    def age(self, model, field, days, **filters):
        model.objects.filter(**filters).update(**{field: timezone.now() - timedelta(days=days)})

    def test_purges_only_expired_data(self):
        ct = ContentType.objects.get_for_model(get_user_model())
        old_history = History.objects.create(user=self.user, content_type=ct, object_id=1)
        History.objects.create(user=self.user, content_type=ct, object_id=2)
        self.age(History, 'viewed_on', 366, pk=old_history.pk)

        old_note = Notification.objects.create(title='old', message='m', is_universal=True)
        new_note = Notification.objects.create(title='new', message='m', is_universal=True)
        self.age(Notification, 'created_at', 91, pk=old_note.pk)
        old_read = NotificationRead.objects.create(user=self.user, notification=new_note)
        self.age(NotificationRead, 'read_at', 91, pk=old_read.pk)

        import uuid
        old_consent = ConsentRecord.objects.create(consent_id=uuid.uuid4(), action='reject', policy_version='1.0')
        ConsentRecord.objects.create(consent_id=uuid.uuid4(), action='reject', policy_version='1.0')
        self.age(ConsentRecord, 'created_at', 3 * 365 + 1, pk=old_consent.pk)

        today = timezone.localdate()
        cache = caches['shared']
        for days_ago in range(0, 6):
            tracking.daily_salt(today - timedelta(days=days_ago))

        out = StringIO()
        call_command('purge_old_data', stdout=out)

        self.assertEqual(History.objects.count(), 1)
        self.assertEqual(list(Notification.objects.values_list('title', flat=True)), ['new'])
        self.assertFalse(NotificationRead.objects.exists())
        self.assertEqual(ConsentRecord.objects.count(), 1)
        self.assertIsNotNone(cache.get(tracking.salt_key(today)))
        self.assertIsNotNone(cache.get(tracking.salt_key(today - timedelta(days=1))))
        for days_ago in range(2, 6):
            self.assertIsNone(cache.get(tracking.salt_key(today - timedelta(days=days_ago))))
        output = out.getvalue()
        for line in ('Deleted 1 history entries', 'Deleted 1 notifications', 'Deleted 1 notification read records',
                     'Deleted 1 consent records', 'Deleted 4 click salts'):
            self.assertIn(line, output)

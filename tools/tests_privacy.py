import hashlib
import importlib
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import caches
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from history.models import History
from . import tracking
from .models import Tool, ToolCategory, ToolClick

BROWSER = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0'


class DailySaltTests(TestCase):
    def setUp(self):
        category = ToolCategory.objects.create(name='Genomics', description='d')
        self.tool = Tool.objects.create(name='BLAST', description='d', short_description='s',
                                        category=category, url='https://example.com/')

    def click(self, ip='1.2.3.4'):
        self.client.get(reverse('tools:tool_access', args=[self.tool.id]), HTTP_USER_AGENT=BROWSER, REMOTE_ADDR=ip)

    def test_salt_is_random_shared_and_daily(self):
        today = timezone.localdate()
        salt = tracking.daily_salt()
        self.assertEqual(len(salt), 64)
        self.assertEqual(tracking.daily_salt(), salt)  # every worker reads the same value
        self.assertEqual(caches['shared'].get(f'tool-click-salt:{today.isoformat()}'), salt)
        self.assertNotEqual(tracking.daily_salt(today - timedelta(days=1)), salt)

    def test_hash_uses_salt_not_secret_key(self):
        self.click()
        visitor = ToolClick.objects.get().visitor_hash
        expected = hashlib.sha256((tracking.daily_salt() + '1.2.3.4' + BROWSER).encode()).hexdigest()
        self.assertEqual(visitor, expected)

    def test_new_salt_gives_new_hash(self):
        self.click()
        caches['shared'].delete(tracking.salt_key(timezone.localdate()))
        caches['shared'].clear()  # also drops the 10-minute de-duplication key
        self.click()
        first, second = ToolClick.objects.order_by('id').values_list('visitor_hash', flat=True)
        self.assertNotEqual(first, second)


class ClearClickDataMigrationTests(TestCase):
    def test_migration_function_wipes_ip_and_user(self):
        """Run the data migration's function against a stand-in for the old model."""
        migration = importlib.import_module('tools.migrations.0014_clear_toolclick_personal_data')
        queryset = mock.MagicMock()
        old_model = mock.MagicMock()
        old_model.objects.exclude.return_value = queryset
        fake_apps = mock.MagicMock()
        fake_apps.get_model.return_value = old_model
        migration.clear_personal_data(fake_apps, None)
        fake_apps.get_model.assert_called_once_with('tools', 'ToolClick')
        queryset.update.assert_called_once_with(ip_address=None, user=None)


class HistoryDedupeTests(TestCase):
    fixtures = ['test_catalog']

    def setUp(self):
        self.user = get_user_model().objects.create_user(email='u@example.com', password='pw-12345678')
        self.client.force_login(self.user)

    def test_repeat_views_within_an_hour_update_one_row(self):
        detail = reverse('tools:tool_detail', args=[9101])
        access = reverse('tools:tool_access', args=[9101])
        self.client.get(detail)
        first_time = History.objects.get().viewed_on
        self.client.get(access, HTTP_USER_AGENT=BROWSER)
        self.client.get(detail)
        self.assertEqual(History.objects.count(), 1)
        self.assertGreaterEqual(History.objects.get().viewed_on, first_time)

    def test_view_after_an_hour_adds_a_row(self):
        self.client.get(reverse('tools:tool_detail', args=[9101]))
        History.objects.update(viewed_on=timezone.now() - timedelta(minutes=61))
        self.client.get(reverse('tools:tool_detail', args=[9101]))
        self.assertEqual(History.objects.count(), 2)

    def test_admin_note_describes_daily_salt(self):
        admin = get_user_model().objects.create_superuser(email='a@example.com', password='pw-12345678')
        self.client.force_login(admin)
        self.assertContains(
            self.client.get(reverse('admin:tools_toolclick_changelist')),
            'No IP address or account is stored. Unique visitors are counted with a random daily value '
            'that is destroyed after a day.',
        )

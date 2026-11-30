from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Notification


class ReadStateTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.alice = User.objects.create_user(email='alice@example.com', password='pw-12345678')
        self.bob = User.objects.create_user(email='bob@example.com', password='pw-12345678')
        self.announcement = Notification.objects.create(title='Hello all', message='m', is_universal=True)
        self.personal = Notification.objects.create(title='For Alice', message='m', user=self.alice)

    def count(self, user):
        self.client.force_login(user)
        return self.client.get(reverse('notifications:notification-count')).json()['count']

    def test_mark_all_read_does_not_affect_other_users(self):
        self.assertEqual(self.count(self.alice), 2)
        self.assertEqual(self.count(self.bob), 1)

        self.client.force_login(self.alice)
        self.client.post(reverse('notifications:mark-all-read'))

        self.assertEqual(self.count(self.alice), 0)
        self.assertEqual(self.count(self.bob), 1)
        self.announcement.refresh_from_db()
        self.assertFalse(self.announcement.is_read)
        self.personal.refresh_from_db()
        self.assertTrue(self.personal.is_read)

    def test_mark_one_universal_read_is_per_user(self):
        self.client.force_login(self.bob)
        self.client.post(reverse('notifications:mark-read', args=[self.announcement.pk]))
        self.assertEqual(self.count(self.bob), 0)
        self.assertEqual(self.count(self.alice), 2)

    def test_list_shows_per_user_unread_state(self):
        self.client.force_login(self.bob)
        self.client.post(reverse('notifications:mark-all-read'))
        self.assertNotContains(self.client.get(reverse('notifications:notification-list')), 'notification-item unread')
        self.client.force_login(self.alice)
        self.assertContains(self.client.get(reverse('notifications:notification-list')), 'notification-item unread')

    def test_cannot_mark_another_users_notification(self):
        self.client.force_login(self.bob)
        response = self.client.post(reverse('notifications:mark-read', args=[self.personal.pk]))
        self.assertEqual(response.status_code, 404)

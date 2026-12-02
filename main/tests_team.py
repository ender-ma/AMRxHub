from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import TeamMember


class TeamArrangementTests(TestCase):
    def member(self, name, order, **extra):
        return TeamMember.objects.create(name=name, role='Role', description='d', order=order, **extra)

    def test_about_page_lists_active_members_by_order_then_name(self):
        self.member('Zara', 10)
        self.member('Bola', 20)
        self.member('Ade', 20)
        self.member('Hidden', 0, is_active=False)
        response = self.client.get(reverse('about'))
        self.assertEqual([m.name for m in response.context['team_members']], ['Zara', 'Ade', 'Bola'])
        self.assertNotContains(response, 'Hidden')

    def test_order_is_editable_from_the_admin_list(self):
        admin = get_user_model().objects.create_superuser(email='admin@example.com', password='pw-12345678')
        self.client.force_login(admin)
        self.member('Zara', 10)
        response = self.client.get(reverse('admin:main_teammember_changelist'))
        self.assertContains(response, 'name="form-0-order"')
        self.assertContains(response, 'name="form-0-is_active"')

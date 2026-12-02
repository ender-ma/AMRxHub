from django.contrib.auth import get_user_model
from django.core.cache import cache, caches
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import ResourceClick, ResourceItem
from .tracking import click_statistics

BROWSER = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0'
GLASS = 9301  # approved link resource in the test_catalog fixture


class ResourceClickTrackingTests(TestCase):
    fixtures = ['test_catalog']

    def setUp(self):
        cache.clear()
        caches['shared'].clear()

    def click(self, pk=GLASS, ip='1.2.3.4', agent=BROWSER):
        return self.client.get(
            reverse('resources:resource_access', args=[pk]),
            HTTP_USER_AGENT=agent, REMOTE_ADDR=ip,
        )

    def test_click_is_recorded_anonymously_and_redirects_to_link(self):
        user = get_user_model().objects.create_user(email='u@example.com', password='pw')
        self.client.force_login(user)
        response = self.click()
        self.assertRedirects(response, 'https://www.who.int/initiatives/glass', fetch_redirect_response=False)
        click = ResourceClick.objects.get()
        field_names = {f.name for f in ResourceClick._meta.get_fields()}
        self.assertFalse({'user', 'ip_address'} & field_names)
        self.assertEqual(len(click.visitor_hash), 64)
        self.assertEqual(ResourceItem.objects.get(pk=GLASS).click_count, 1)

    def test_pdf_resource_redirects_to_file(self):
        item = ResourceItem.objects.get(pk=GLASS)
        item.pdf_file = SimpleUploadedFile('report.pdf', b'%PDF-1.4', content_type='application/pdf')
        item.save()
        response = self.click()
        self.assertRedirects(response, item.pdf_file.url, fetch_redirect_response=False)
        self.assertEqual(ResourceClick.objects.count(), 1)

    def test_repeat_clicks_from_same_visitor_count_once(self):
        self.click()
        self.click()
        self.click(ip='5.6.7.8')
        self.assertEqual(ResourceClick.objects.count(), 2)

    def test_bots_are_ignored(self):
        self.click(agent='Googlebot/2.1')
        self.click(agent='')
        self.assertEqual(ResourceClick.objects.count(), 0)

    def test_unpublished_or_empty_resource_404s_without_counting(self):
        cases = (
            {'approval_status': 'pending'},
            {'approval_status': 'approved', 'is_active': False},
            {'is_active': True, 'link': ''},
        )
        for changes in cases:
            with self.subTest(**changes):
                ResourceItem.objects.filter(pk=GLASS).update(**changes)
                self.assertEqual(self.click().status_code, 404)
        self.assertEqual(ResourceClick.objects.count(), 0)

    def test_category_page_links_through_tracker(self):
        response = self.client.get(reverse('resources:category_resources', args=[9201]))
        self.assertContains(response, reverse('resources:resource_access', args=[GLASS]))
        self.assertNotContains(response, 'href="https://www.who.int/initiatives/glass"')

    def test_statistics(self):
        self.click()
        self.click(ip='5.6.7.8')
        stats = click_statistics()
        month = stats['periods'][2]
        self.assertEqual(month['clicks'], 2)
        self.assertEqual(month['visitors'], 2)
        self.assertEqual(month['top_resources'][0]['resource__id'], GLASS)
        self.assertEqual(stats['all_time'], 2)
        self.assertNotIn(GLASS, [r['id'] for r in stats['unused_resources']])


class ResourceClickAdminTests(TestCase):
    fixtures = ['test_catalog']

    def setUp(self):
        caches['shared'].clear()
        admin = get_user_model().objects.create_superuser(email='admin@example.com', password='pw-12345678')
        self.client.force_login(admin)

    def test_stats_page_and_item_columns_render(self):
        self.client.get(reverse('resources:resource_access', args=[GLASS]), HTTP_USER_AGENT=BROWSER)
        response = self.client.get(reverse('admin:resources_resourceclick_changelist'))
        self.assertContains(response, 'Resource usage')
        self.assertContains(response, 'GLASS Report')
        response = self.client.get(reverse('admin:resources_resourceitem_changelist'))
        self.assertContains(response, 'Clicks (7d)')

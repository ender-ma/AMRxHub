from datetime import timedelta

from django.contrib.sites.models import Site
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from resources.models import ResourceCategory
from tools.models import Tool

BASE = 'https://amrxhub.helixbiogeninstitute.org'


class SitemapTests(TestCase):
    fixtures = ['test_catalog']

    def setUp(self):
        cache.clear()  # the sitemap is cached for an hour
        Site.objects.filter(pk=1).update(domain='amrxhub.helixbiogeninstitute.org')
        Site.objects.clear_cache()

    def get(self):
        response = self.client.get('/sitemap.xml')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/xml')
        return response.content.decode()

    def test_static_pages_and_public_content(self):
        xml = self.get()
        for path in ('/', '/tools/', '/resources/', '/glossary/', '/privacy_policy/', '/auth/terms/',
                     '/cookie-policy/', '/sponsorship-policy/', '/curation-policy/'):
            self.assertIn(f'<loc>{BASE}{path}</loc>', xml)
        self.assertIn(f'<loc>{BASE}/tools/tool/9101/</loc>', xml)
        self.assertIn(f'<loc>{BASE}/resources/category/9201/</loc>', xml)

    def test_hidden_content_is_left_out(self):
        xml = self.get()
        for pk in (9103, 9104):  # pending and inactive tools in the fixture
            self.assertNotIn(f'/tools/tool/{pk}/', xml)
        self.assertNotIn('/auth/login/', xml)
        self.assertNotIn('#term/', xml)

    def test_new_tool_appears_without_editing_a_file(self):
        tool = Tool.objects.create(name='New', description='d', short_description='s',
                                   category_id=9002, url='https://example.com/')
        self.assertIn(f'/tools/tool/{tool.pk}/', self.get())

    def test_empty_or_inactive_resource_category_is_left_out(self):
        empty = ResourceCategory.objects.create(name='Empty', description='d')
        ResourceCategory.objects.filter(pk=9201).update(is_active=False)
        xml = self.get()
        self.assertNotIn(f'/resources/category/{empty.pk}/', xml)
        self.assertNotIn('/resources/category/9201/', xml)


class RobotsTests(TestCase):
    def test_robots_points_at_this_sites_sitemap(self):
        response = self.client.get('/robots.txt', secure=True, HTTP_HOST='amrxhub.helixbiogeninstitute.org')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/plain; charset=utf-8')
        text = response.content.decode()
        self.assertIn('User-agent: *', text)
        self.assertTrue(text.rstrip().endswith('Sitemap: https://amrxhub.helixbiogeninstitute.org/sitemap.xml'))
        self.assertEqual(text.count('Sitemap:'), 1)


class SponsoredPlacementTests(TestCase):
    fixtures = ['test_catalog']

    def sponsor(self, pk=9101, start=-1, end=1, name='Acme Diagnostics'):
        today = timezone.localdate()
        Tool.objects.filter(pk=pk).update(is_sponsored=True, sponsor_name=name,
                                          sponsored_from=today + timedelta(days=start),
                                          sponsored_until=today + timedelta(days=end))

    def test_slot_shows_tools_sponsored_today_with_label(self):
        self.sponsor()
        response = self.client.get(reverse('tools:tools_home'))
        self.assertContains(response, 'Sponsored · Acme Diagnostics')
        self.assertContains(response, 'list-card--sponsored')
        self.assertContains(response, reverse('sponsorship_policy'))

    def test_placement_ends_automatically(self):
        for start, end in ((-10, -1), (1, 5)):  # ended yesterday / starts tomorrow
            with self.subTest(start=start, end=end):
                self.sponsor(start=start, end=end)
                self.assertNotContains(self.client.get(reverse('tools:tools_home')), 'Sponsored ·')

    def test_unapproved_or_inactive_tools_never_show(self):
        self.sponsor(pk=9103)  # pending
        self.sponsor(pk=9104)  # inactive
        self.assertNotContains(self.client.get(reverse('tools:tools_home')), 'Sponsored ·')

    def test_normal_listing_is_unchanged(self):
        self.sponsor()
        for name, args in (('tools:category_tools', [9002]), ('tools:tool_detail', [9101])):
            with self.subTest(page=name):
                self.assertNotContains(self.client.get(reverse(name, args=args)), 'Sponsored')

    def test_badge_differs_from_featured(self):
        Tool.objects.filter(pk=9101).update(is_featured=True)
        self.sponsor()
        html = self.client.get(reverse('tools:tools_home')).content.decode()
        self.assertIn('class="sponsored-badge"', html)
        self.assertIn('fa-star"></i> Featured', html)

    def test_validation(self):
        from django.core.exceptions import ValidationError
        tool = Tool.objects.get(pk=9101)
        tool.is_sponsored = True
        with self.assertRaises(ValidationError) as ctx:
            tool.full_clean()
        self.assertTrue({'sponsor_name', 'sponsored_from', 'sponsored_until'} <= set(ctx.exception.message_dict))
        tool.sponsor_name = 'Acme'
        tool.sponsored_from = timezone.localdate()
        tool.sponsored_until = tool.sponsored_from - timedelta(days=1)
        with self.assertRaises(ValidationError) as ctx:
            tool.full_clean()
        self.assertIn('sponsored_until', ctx.exception.message_dict)
        pending = Tool.objects.get(pk=9103)
        pending.is_sponsored, pending.sponsor_name = True, 'Acme'
        pending.sponsored_from = pending.sponsored_until = timezone.localdate()
        with self.assertRaises(ValidationError) as ctx:
            pending.full_clean()
        self.assertIn('is_sponsored', ctx.exception.message_dict)

    def test_admin_has_sponsorship_fields_and_filters(self):
        from django.contrib.auth import get_user_model
        admin = get_user_model().objects.create_superuser(email='a@example.com', password='pw-12345678')
        self.client.force_login(admin)
        changelist = self.client.get(reverse('admin:tools_tool_changelist'))
        self.assertContains(changelist, 'is_sponsored')
        self.assertContains(changelist, 'sponsored_from')
        form = self.client.get(reverse('admin:tools_tool_change', args=[9101]))
        for field in ('is_sponsored', 'sponsor_name', 'sponsored_from', 'sponsored_until'):
            self.assertContains(form, f'name="{field}"')


class AdvertSponsorLabelTests(TestCase):
    def test_label_markup_and_field(self):
        from main.models import Advertisement
        self.assertTrue(hasattr(Advertisement, 'sponsor_name'))
        from pathlib import Path
        from django.conf import settings
        template = (Path(settings.BASE_DIR) / 'main/templates/main/home.html').read_text(encoding='utf-8')
        self.assertIn('Sponsored · {{ advert.sponsor_name }}', template)

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from .models import ResourceCategory, ResourceItem


class UnpublishedResourceTests(TestCase):
    fixtures = ['test_catalog']

    def setUp(self):
        cache.clear()  # the search API is cached for a day
        self.category = ResourceCategory.objects.get(pk=9201)
        self.hidden = []
        for title, changes in (
            ('Rejected Report', {'approval_status': 'rejected'}),
            ('Pending Report', {'approval_status': 'pending'}),
            ('Inactive Report', {'is_active': False}),
        ):
            item = ResourceItem.objects.get(pk=9301)
            item.pk = None
            item.title = title
            for field, value in changes.items():
                setattr(item, field, value)
            item.save()
            self.hidden.append(item)

    def test_hidden_from_list_detail_and_search(self):
        category_page = self.client.get(reverse('resources:category_resources', args=[self.category.pk]))
        self.assertContains(category_page, 'GLASS Report')
        self.assertContains(category_page, '1 resource in this category')
        names = {entry['name'] for entry in self.client.get(reverse('search_catalog')).json()}
        self.assertIn('GLASS Report', names)
        for item in self.hidden:
            with self.subTest(item=item.title):
                self.assertNotContains(category_page, item.title)
                self.assertNotIn(item.title, names)
                self.assertEqual(self.client.get(reverse('resources:resource_detail', args=[item.pk])).status_code, 404)

    def test_inactive_category_is_hidden(self):
        ResourceCategory.objects.filter(pk=self.category.pk).update(is_active=False)
        self.assertNotContains(self.client.get(reverse('resources:resources_list')), self.category.name)
        self.assertEqual(self.client.get(reverse('resources:category_resources', args=[self.category.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('resources:resource_detail', args=[9301])).status_code, 404)
        names = {entry['name'] for entry in self.client.get(reverse('search_catalog')).json()}
        self.assertNotIn('GLASS Report', names)

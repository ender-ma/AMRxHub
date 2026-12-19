"""sitemap.xml, built from the database so new tools appear automatically.

Only public pages are listed: approved, active tools; active resource
categories (the resource detail page has no template yet, so the category
pages, which list every published item, stand in for it); and the glossary,
whose terms live at #term/<slug> fragments that search engines ignore.
"""
from django.contrib.sitemaps import Sitemap
from django.db.models import Max
from django.urls import reverse

from resources.views import public_categories
from tools.models import Tool

from .models import GlossaryTerm


class HttpsSitemap(Sitemap):
    protocol = "https"


class StaticPagesSitemap(HttpsSitemap):
    changefreq = "weekly"

    PAGES = {
        "home": 1.0,
        "tools:tools_home": 1.0,
        "resources:resources_list": 0.9,
        "about": 0.8,
        "help": 0.8,
        "documentation": 0.8,
        "collaborators": 0.6,
        "affiliations": 0.6,
        "privacy_policy": 0.5,
        "authentication:terms": 0.5,
        "cookie_policy": 0.5,
        "sponsorship_policy": 0.5,
        "curation_policy": 0.5,
        "release_notes": 0.4,
    }

    def items(self):
        return list(self.PAGES)

    def location(self, item):
        return reverse(item)

    def priority(self, item):
        return self.PAGES[item]


class GlossarySitemap(HttpsSitemap):
    changefreq = "weekly"
    priority = 0.8

    def items(self):
        return ["glossary"]

    def location(self, item):
        return reverse("glossary")

    def lastmod(self, item):
        return GlossaryTerm.objects.filter(approval_status="approved", is_active=True).aggregate(
            latest=Max("updated_at")
        )["latest"]


class ToolSitemap(HttpsSitemap):
    changefreq = "weekly"
    priority = 0.7

    def items(self):
        return Tool.objects.filter(
            approval_status="approved", is_active=True, category__is_active=True
        ).order_by("pk")

    def location(self, tool):
        return reverse("tools:tool_detail", args=[tool.pk])

    def lastmod(self, tool):
        return tool.updated_at


class ResourceCategorySitemap(HttpsSitemap):
    changefreq = "weekly"
    priority = 0.7

    def items(self):
        return public_categories().filter(published_count__gt=0).order_by("pk")

    def location(self, category):
        return reverse("resources:category_resources", args=[category.pk])


SITEMAPS = {
    "pages": StaticPagesSitemap,
    "glossary": GlossarySitemap,
    "tools": ToolSitemap,
    "resources": ResourceCategorySitemap,
}

"""Tests for the public API (/api/v1/)."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import caches
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from api.throttling import BurstRateThrottle, SustainedRateThrottle
from resources.models import ResourceCategory, ResourceItem
from tools.models import Tool, ToolCategory

# Names of fields that must never appear anywhere in an API response
FORBIDDEN_KEYS = {
    "id", "pk", "approval_status", "rejection_reason", "is_featured", "is_sponsored",
    "sponsor_name", "sponsored_from", "sponsored_until", "click_count", "is_active",
    "added_by", "approved_by", "updated_by", "approved_at", "internal_notes", "notes",
    "logo", "screenshot", "image", "pdf_file", "file", "email", "user",
    "link_checked_at", "link_fail_count", "link_last_strike_at", "link_auto_flagged", "link_auto_flagged_at",
}
# Values planted in hidden fields; none may leak into any response body
SECRETS = [
    "SECRET-REJECTION-REASON", "SECRET-SPONSOR", "submitter@example.com",
    "approver@example.com", "tool_logos/secret-logo.png", "resources/pdfs/secret.pdf",
]


def all_keys(data):
    if isinstance(data, dict):
        for key, value in data.items():
            yield key
            yield from all_keys(value)
    elif isinstance(data, list):
        for item in data:
            yield from all_keys(item)


class APITestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.submitter = User.objects.create_user(email="submitter@example.com", password="pw-12345678")
        cls.approver = User.objects.create_user(email="approver@example.com", password="pw-12345678")

        cls.kleb = ToolCategory.objects.create(
            name="Klebsiella pneumoniae", description="K. pneumoniae tools", category_type="organism",
        )
        cls.ecoli = ToolCategory.objects.create(
            name="Escherichia coli", description="E. coli tools", category_type="organism",
        )
        cls.general = ToolCategory.objects.create(
            name="Genome Analysis", description="General tools", category_type="general",
        )
        cls.hidden_category = ToolCategory.objects.create(
            name="Retired", description="Inactive", category_type="organism", is_active=False,
        )
        cls.tool = cls.make_tool(
            "Kleborate", cls.kleb, tool_type="download",
            description="Genotyping for Klebsiella", features="MLST\nResistance genes\n",
            rejection_reason="SECRET-REJECTION-REASON", is_featured=True,
            logo="tool_logos/secret-logo.png", license="GPL-3.0",
        )
        cls.make_tool("ResFinder", cls.general, tool_type="web", description="Finds resistance genes")
        cls.make_tool("EcoliTyper", cls.ecoli, tool_type="web", description="Typing E. coli")
        cls.pending = cls.make_tool("Pending Tool", cls.kleb, approval_status="pending")
        cls.rejected = cls.make_tool("Rejected Tool", cls.kleb, approval_status="rejected")
        cls.inactive = cls.make_tool("Inactive Tool", cls.kleb, is_active=False)
        cls.in_hidden_category = cls.make_tool("Orphan Tool", cls.hidden_category)

        cls.guides = ResourceCategory.objects.create(name="Guides", icon="fas fa-book")
        cls.hidden_resource_category = ResourceCategory.objects.create(
            name="Old", icon="fas fa-book", is_active=False,
        )
        cls.resource = ResourceItem.objects.create(
            category=cls.guides, title="AMR Primer", description="An introduction",
            link="https://example.org/primer", pdf_file="resources/pdfs/secret.pdf",
            added_by=cls.submitter, approved_by=cls.approver,
        )
        cls.hidden_resources = [
            ResourceItem.objects.create(category=cls.guides, title="Pending Guide", description="d",
                                        approval_status="pending"),
            ResourceItem.objects.create(category=cls.guides, title="Rejected Guide", description="d",
                                        approval_status="rejected"),
            ResourceItem.objects.create(category=cls.guides, title="Inactive Guide", description="d",
                                        is_active=False),
            ResourceItem.objects.create(category=cls.hidden_resource_category, title="Orphan Guide",
                                        description="d"),
        ]

    @classmethod
    def make_tool(cls, name, category, **extra):
        fields = dict(
            description="A tool", short_description=f"{name} in brief", url="https://example.org/",
            added_by=cls.submitter, approved_by=cls.approver, sponsor_name="SECRET-SPONSOR",
        )
        fields.update(extra)
        return Tool.objects.create(name=name, category=category, **fields)

    def setUp(self):
        caches["api"].clear()

    def get_json(self, url, **headers):
        response = self.client.get(url, headers={"accept": "application/json", **headers})
        self.assertEqual(response.status_code, 200, response.content[:500])
        return response.json()

    def slugs(self, url):
        return [record["slug"] for record in self.get_json(url)["results"]]


class SlugTests(APITestCase):
    def test_slugs_are_filled_from_names(self):
        self.assertEqual(self.tool.slug, "kleborate")
        self.assertEqual(self.kleb.slug, "klebsiella-pneumoniae")
        self.assertEqual(self.resource.slug, "amr-primer")

    def test_clashing_names_get_numbered_slugs(self):
        second = self.make_tool("Kleborate", self.general)
        third = self.make_tool("Kleborate", self.general)
        self.assertEqual([second.slug, third.slug], ["kleborate-2", "kleborate-3"])

    def test_dashes_slashes_and_full_stops_separate_words(self):
        self.assertEqual(self.make_tool("ResFinder 4.0", self.general).slug, "resfinder-4-0")
        item = ResourceItem.objects.create(category=self.guides, title="WHO/FAO Plan 2026–2036", description="d")
        self.assertEqual(item.slug, "who-fao-plan-2026-2036")

    def test_slug_does_not_change_on_rename(self):
        self.tool.name = "Kleborate 3"
        self.tool.save()
        self.tool.refresh_from_db()
        self.assertEqual(self.tool.slug, "kleborate")

    def test_tool_and_resource_categories_never_share_a_slug(self):
        clash = ResourceCategory.objects.create(name="Genome Analysis", icon="fas fa-book")
        self.assertEqual(clash.slug, "genome-analysis-2")
        # A new category given a slug that is taken gets a fresh one from its name
        other = ResourceCategory.objects.create(name="Other", icon="x", slug="genome-analysis")
        self.assertEqual(other.slug, "other")
        # Changing an existing category to a taken slug is refused
        self.guides.slug = "klebsiella-pneumoniae"
        with self.assertRaises(ValidationError):
            self.guides.save()
        with self.assertRaises(ValidationError):
            ToolCategory(name="Another", description="d", slug="guides").full_clean()

    def test_copied_record_gets_its_own_slug(self):
        copy = Tool.objects.get(pk=self.tool.pk)
        copy.pk = None
        copy.save()
        self.assertEqual(copy.slug, "kleborate-2")

    def test_admin_still_sees_every_record(self):
        self.assertEqual(Tool._default_manager.name, "objects")
        self.assertEqual(Tool.objects.count(), 7)
        self.assertEqual(Tool.public.count(), 3)
        self.assertEqual(ResourceItem._default_manager.name, "objects")
        self.assertEqual(ResourceItem.public.count(), 1)


class VisibilityTests(APITestCase):
    def test_lists_show_only_public_records(self):
        self.assertEqual(self.slugs("/api/v1/tools/"), ["ecolityper", "kleborate", "resfinder"])
        self.assertEqual(self.slugs("/api/v1/resources/"), ["amr-primer"])

    def test_hidden_tools_return_404(self):
        for tool in [self.pending, self.rejected, self.inactive, self.in_hidden_category]:
            response = self.client.get(f"/api/v1/tools/{tool.slug}/")
            self.assertEqual(response.status_code, 404, tool.name)

    def test_hidden_resources_return_404(self):
        for item in self.hidden_resources:
            response = self.client.get(f"/api/v1/resources/{item.slug}/")
            self.assertEqual(response.status_code, 404, item.title)

    def test_lookup_is_by_slug_not_id(self):
        self.assertEqual(self.client.get(f"/api/v1/tools/{self.tool.pk}/").status_code, 404)
        self.assertEqual(self.get_json("/api/v1/tools/kleborate/")["name"], "Kleborate")

    def test_categories_list_both_kinds_and_hide_inactive(self):
        data = self.get_json("/api/v1/categories/")["results"]
        kinds = {c["slug"]: (c["kind"], c["category_type"], c["record_count"]) for c in data}
        self.assertEqual(kinds, {
            "escherichia-coli": ("tool", "organism", 1),
            "genome-analysis": ("tool", "general", 1),
            "guides": ("resource", None, 1),
            "klebsiella-pneumoniae": ("tool", "organism", 1),
        })
        self.assertEqual(self.get_json("/api/v1/categories/guides/")["kind"], "resource")
        self.assertEqual(self.client.get("/api/v1/categories/retired/").status_code, 404)
        self.assertEqual(self.client.get("/api/v1/categories/old/").status_code, 404)

    def test_organisms_list_only_active_organism_categories(self):
        self.assertEqual(self.slugs("/api/v1/organisms/"), ["escherichia-coli", "klebsiella-pneumoniae"])
        self.assertEqual(self.client.get("/api/v1/organisms/genome-analysis/").status_code, 404)

    def test_only_get_is_allowed(self):
        for method in ("post", "put", "patch", "delete"):
            response = getattr(self.client, method)("/api/v1/tools/kleborate/")
            self.assertEqual(response.status_code, 405, method)


class FieldTests(APITestCase):
    URLS = [
        "/api/v1/", "/api/v1/tools/", "/api/v1/tools/kleborate/", "/api/v1/resources/",
        "/api/v1/resources/amr-primer/", "/api/v1/categories/", "/api/v1/categories/guides/",
        "/api/v1/organisms/",
    ]

    def test_no_left_out_field_appears(self):
        for url in self.URLS:
            response = self.client.get(url, headers={"accept": "application/json"})
            self.assertEqual(response.status_code, 200, url)
            leaked = FORBIDDEN_KEYS & set(all_keys(response.json()))
            self.assertFalse(leaked, f"{url} includes {leaked}")
            body = response.content.decode()
            for secret in SECRETS:
                self.assertNotIn(secret, body, url)

    def test_browsable_api_leaks_nothing(self):
        response = self.client.get("/api/v1/tools/kleborate/", headers={"accept": "text/html"})
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        for secret in SECRETS:
            self.assertNotIn(secret, body)

    def test_tool_fields(self):
        data = self.get_json("/api/v1/tools/kleborate/")
        self.assertEqual(list(data), [
            "slug", "name", "short_description", "description", "tool_type", "tool_type_label",
            "url", "category", "institution", "author", "version", "licence", "requirements",
            "features", "created_at", "updated_at", "page_url", "suggested_by_name",
        ])
        self.assertEqual(data["category"], {
            "slug": "klebsiella-pneumoniae", "name": "Klebsiella pneumoniae",
            "kind": "tool", "category_type": "organism",
        })
        self.assertEqual(data["features"], ["MLST", "Resistance genes"])
        self.assertEqual(data["licence"], "GPL-3.0")
        self.assertEqual(data["page_url"], f"https://amrxhub.helixbiogeninstitute.org/tools/tool/{self.tool.pk}/")

    def test_resource_fields(self):
        data = self.get_json("/api/v1/resources/amr-primer/")
        self.assertEqual(list(data), [
            "slug", "title", "description", "link", "category", "created_at", "updated_at", "page_url",
            "suggested_by_name",
        ])
        self.assertEqual(data["category"]["kind"], "resource")
        self.assertIsNone(data["category"]["category_type"])
        self.assertEqual(
            data["page_url"], f"https://amrxhub.helixbiogeninstitute.org/resources/item/{self.resource.pk}/"
        )

    @override_settings(SITE_BASE_URL="https://staging.example.org")
    def test_page_url_follows_site_base_url(self):
        data = self.get_json("/api/v1/categories/guides/")
        self.assertEqual(data["page_url"], f"https://staging.example.org/resources/category/{self.guides.pk}/")


class FilterTests(APITestCase):
    def test_organism_filter(self):
        self.assertEqual(self.slugs("/api/v1/tools/?organism=klebsiella-pneumoniae"), ["kleborate"])

    def test_organism_filter_ignores_general_categories(self):
        self.assertEqual(self.slugs("/api/v1/tools/?organism=genome-analysis"), [])

    def test_category_filter(self):
        self.assertEqual(self.slugs("/api/v1/tools/?category=genome-analysis"), ["resfinder"])
        self.assertEqual(self.slugs("/api/v1/resources/?category=guides"), ["amr-primer"])
        self.assertEqual(self.slugs("/api/v1/resources/?category=genome-analysis"), [])

    def test_tool_type_filter(self):
        self.assertEqual(self.slugs("/api/v1/tools/?tool_type=web"), ["ecolityper", "resfinder"])
        response = self.client.get("/api/v1/tools/?tool_type=nonsense")
        self.assertEqual(response.status_code, 400)

    def test_search(self):
        self.assertEqual(self.slugs("/api/v1/tools/?search=resistance"), ["resfinder"])  # description
        self.assertEqual(self.slugs("/api/v1/tools/?search=kleb"), ["kleborate"])  # name
        self.assertEqual(self.slugs("/api/v1/tools/?search=pending"), [])  # hidden stays hidden
        self.assertEqual(self.slugs("/api/v1/resources/?search=introduction"), ["amr-primer"])

    def test_filters_combine(self):
        self.assertEqual(self.slugs("/api/v1/tools/?organism=klebsiella-pneumoniae&tool_type=web"), [])


class PaginationTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for n in range(120):
            cls.make_tool(f"Bulk {n:03d}", cls.general)

    def test_default_page_size_is_25(self):
        data = self.get_json("/api/v1/tools/")
        self.assertEqual(data["count"], 123)
        self.assertEqual(len(data["results"]), 25)
        self.assertIn("page=2", data["next"])

    def test_page_size_is_capped_at_100(self):
        self.assertEqual(len(self.get_json("/api/v1/tools/?page_size=10")["results"]), 10)
        self.assertEqual(len(self.get_json("/api/v1/tools/?page_size=500")["results"]), 100)

    def test_paging_through_returns_every_tool_once_in_name_order(self):
        seen, url = [], "/api/v1/tools/?page_size=50"
        while url:
            data = self.get_json(url)
            seen += [t["name"] for t in data["results"]]
            url = data["next"]
        self.assertEqual(len(seen), 123)
        self.assertEqual(seen, sorted(seen, key=str.lower))

    def test_queries_do_not_grow_with_page_size(self):
        for url in ["/api/v1/tools/", "/api/v1/resources/", "/api/v1/categories/", "/api/v1/organisms/"]:
            caches["api"].clear()
            with CaptureQueriesContext(connection) as small:
                self.get_json(f"{url}?page_size=2")
            caches["api"].clear()
            with self.assertNumQueries(len(small.captured_queries)):
                self.get_json(f"{url}?page_size=100")


class CacheTests(APITestCase):
    def test_responses_are_cached_but_still_throttled(self):
        self.get_json("/api/v1/tools/")
        with mock.patch.object(Tool.public, "get_queryset", side_effect=AssertionError("not cached")):
            self.get_json("/api/v1/tools/")
        rates = {"api_burst": "1/minute", "api_sustained": "1000/day"}
        with mock.patch.object(BurstRateThrottle, "THROTTLE_RATES", rates):
            caches["api"].clear()
            self.get_json("/api/v1/tools/", x_real_ip="203.0.113.9")
            self.assertEqual(
                self.client.get("/api/v1/tools/", headers={"x-real-ip": "203.0.113.9"}).status_code, 429,
            )

    def test_cached_html_holds_no_csrf_token_or_cookie(self):
        response = self.client.get("/api/v1/tools/", headers={"accept": "text/html"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("csrftoken", response.cookies)
        self.assertNotIn("Cookie", response.get("Vary", ""))
        self.assertIn('"csrfToken": ""', response.content.decode())


class ThrottleTests(APITestCase):
    RATES = {"api_burst": "2/minute", "api_sustained": "1000/day"}

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(BurstRateThrottle, "THROTTLE_RATES", self.RATES)
        patcher.start()
        self.addCleanup(patcher.stop)

    def get(self, url="/api/v1/tools/", **headers):
        return self.client.get(url, headers={"accept": "application/json", **headers})

    def test_clients_are_identified_by_x_real_ip(self):
        for _ in range(2):
            self.assertEqual(self.get(x_real_ip="198.51.100.1").status_code, 200)
        blocked = self.get(x_real_ip="198.51.100.1")
        self.assertEqual(blocked.status_code, 429)
        self.assertTrue(int(blocked["Retry-After"]) > 0)
        self.assertEqual(self.get(x_real_ip="198.51.100.2").status_code, 200)

    def test_client_supplied_x_forwarded_for_is_ignored(self):
        for n in range(2):
            self.get(x_real_ip="198.51.100.1", x_forwarded_for=f"10.0.0.{n}")
        self.assertEqual(self.get(x_real_ip="198.51.100.1", x_forwarded_for="10.0.0.99").status_code, 429)

    def test_without_x_real_ip_x_forwarded_for_is_still_ignored(self):
        for n in range(2):
            self.assertEqual(self.get(x_forwarded_for=f"10.0.0.{n}").status_code, 200)
        self.assertEqual(self.get(x_forwarded_for="10.0.0.99").status_code, 429)

    def test_throttle_counts_live_in_the_api_cache(self):
        self.get(x_real_ip="198.51.100.1")
        self.assertIsNotNone(caches["api"].get("throttle_api_burst_198.51.100.1"))
        self.assertIsNone(caches["shared"].get("throttle_api_burst_198.51.100.1"))
        self.assertIsNone(caches["default"].get("throttle_api_burst_198.51.100.1"))

    def test_sustained_throttle_applies(self):
        rates = {"api_burst": "1000/minute", "api_sustained": "1/day"}
        with mock.patch.object(SustainedRateThrottle, "THROTTLE_RATES", rates):
            self.get(x_real_ip="198.51.100.3")
            response = self.get(x_real_ip="198.51.100.3")
        self.assertEqual(response.status_code, 429)
        self.assertIn("Retry-After", response)

    def test_rates_come_from_settings(self):
        from django.conf import settings
        self.assertEqual(settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], {
            "api_burst": "60/minute", "api_sustained": "5000/day",
        })


class CORSTests(APITestCase):
    ORIGIN = {"origin": "https://researcher.example.org"}

    def test_api_responses_allow_any_origin(self):
        response = self.client.get("/api/v1/tools/", headers=self.ORIGIN)
        self.assertEqual(response["Access-Control-Allow-Origin"], "*")
        self.assertNotIn("Access-Control-Allow-Credentials", response)

    def test_preflight_allows_only_get_and_options(self):
        response = self.client.options(
            "/api/v1/tools/", headers={**self.ORIGIN, "access-control-request-method": "GET"},
        )
        self.assertEqual(response["Access-Control-Allow-Origin"], "*")
        self.assertEqual(response["Access-Control-Allow-Methods"], "GET, OPTIONS")

    def test_no_cors_headers_elsewhere(self):
        for url in ["/", "/tools/", "/api/search-catalog/", "/api/v1x/", "/sitemap.xml"]:
            response = self.client.get(url, headers=self.ORIGIN)
            self.assertNotIn("Access-Control-Allow-Origin", response, url)

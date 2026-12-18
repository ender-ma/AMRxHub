"""Tests for the catalogue export: `manage.py export_catalogue` and /api/v1/export/."""
import csv
import io
import json
import re
import tempfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.cache import caches
from django.core.management import call_command
from django.core.management.base import CommandError

from api import catalogue
from api.tests import FORBIDDEN_KEYS, SECRETS, APITestCase, all_keys
from api.throttling import BurstRateThrottle
from tools.models import Tool

TOOL_COLUMNS = [
    "slug", "name", "short_description", "description", "tool_type", "tool_type_label", "url",
    "category_slug", "category_name", "category_kind", "category_type", "institution", "author",
    "version", "licence", "requirements", "features", "created_at", "updated_at", "page_url", "suggested_by_name",
]
RESOURCE_COLUMNS = [
    "slug", "title", "description", "link", "category_slug", "category_name", "category_kind",
    "category_type", "created_at", "updated_at", "page_url", "suggested_by_name",
]
HIDDEN_TOOLS = {"pending-tool", "rejected-tool", "inactive-tool", "orphan-tool"}
HIDDEN_RESOURCES = {"pending-guide", "rejected-guide", "inactive-guide", "orphan-guide"}


def parse_csv(text):
    rows = list(csv.reader(io.StringIO(text)))
    return rows[0], [dict(zip(rows[0], row)) for row in rows[1:]]


class ExportTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.make_tool("Université Tool", cls.general, institution="Université Paris Cité")

    def export(self, release="v1.2.3"):
        # Round trip through JSON, exactly as the file and endpoint are written
        return json.loads(catalogue.catalogue_json(catalogue.build_catalogue(release)))

    def api_records(self, url):
        records = []
        url = f"{url}?page_size=100"
        while url:
            page = self.get_json(url)
            records += page["results"]
            url = page["next"]
        return records


class ExportContentTests(ExportTestCase):
    def test_export_matches_the_api(self):
        data = self.export()
        by_slug = lambda records: sorted(records, key=lambda r: r["slug"])  # noqa: E731
        self.assertEqual(data["tools"], by_slug(self.api_records("/api/v1/tools/")))
        self.assertEqual(data["resources"], by_slug(self.api_records("/api/v1/resources/")))
        self.assertEqual(data["categories"], by_slug(self.api_records("/api/v1/categories/")))
        self.assertEqual(data["tools"][0], self.get_json(f"/api/v1/tools/{data['tools'][0]['slug']}/"))

    def test_header(self):
        data = self.export("v1.2.3")
        self.assertEqual(list(data), [
            "release", "generated_at", "licence", "api_version", "counts", "categories", "tools", "resources",
        ])
        self.assertEqual(data["release"], "v1.2.3")
        self.assertRegex(data["generated_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(data["licence"], settings.METADATA_LICENCE)
        self.assertEqual(data["api_version"], "v1")
        self.assertEqual(data["counts"], {"categories": 4, "tools": 4, "resources": 1})

    def test_generated_at_is_utc(self):
        from datetime import datetime, timedelta, timezone
        lagos = datetime(2026, 12, 8, 13, 30, tzinfo=timezone(timedelta(hours=1)))
        self.assertEqual(catalogue.build_catalogue("v1", generated_at=lagos)["generated_at"], "2026-12-08T12:30:00Z")

    def test_records_are_sorted_by_slug(self):
        data = self.export()
        for section in ("categories", "tools", "resources"):
            slugs = [record["slug"] for record in data[section]]
            self.assertEqual(slugs, sorted(slugs), section)

    def test_only_public_records_are_exported(self):
        data = self.export()
        self.assertEqual({t["slug"] for t in data["tools"]}, {"ecolityper", "kleborate", "resfinder", "universite-tool"})
        self.assertFalse(HIDDEN_TOOLS & {t["slug"] for t in data["tools"]})
        self.assertFalse(HIDDEN_RESOURCES & {r["slug"] for r in data["resources"]})
        self.assertNotIn("retired", {c["slug"] for c in data["categories"]})
        self.assertNotIn("old", {c["slug"] for c in data["categories"]})

    def test_no_left_out_field_or_personal_data(self):
        data = self.export()
        self.assertFalse(FORBIDDEN_KEYS & set(all_keys(data)))
        texts = [
            catalogue.catalogue_json(data), catalogue.tools_csv(data["tools"]),
            catalogue.resources_csv(data["resources"]),
        ]
        for text in texts:
            for secret in SECRETS:
                self.assertNotIn(secret, text)
            self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.\w+", text))
        self.assertEqual(catalogue.email_addresses(data), [])

    def test_tools_csv(self):
        data = self.export()
        columns, rows = parse_csv(catalogue.tools_csv(data["tools"]))
        self.assertEqual(columns, TOOL_COLUMNS)
        self.assertEqual([row["slug"] for row in rows], [t["slug"] for t in data["tools"]])
        kleborate = next(row for row in rows if row["slug"] == "kleborate")
        self.assertEqual(kleborate["features"], "MLST; Resistance genes")
        self.assertEqual(kleborate["category_slug"], "klebsiella-pneumoniae")
        self.assertEqual(kleborate["category_type"], "organism")
        self.assertEqual(kleborate["licence"], "GPL-3.0")
        universite = next(row for row in rows if row["slug"] == "universite-tool")
        self.assertEqual(universite["institution"], "Université Paris Cité")

    def test_resources_csv(self):
        data = self.export()
        columns, rows = parse_csv(catalogue.resources_csv(data["resources"]))
        self.assertEqual(columns, RESOURCE_COLUMNS)
        self.assertEqual(rows[0]["slug"], "amr-primer")
        self.assertEqual(rows[0]["category_type"], "")  # null becomes an empty cell

    def test_csv_columns_do_not_depend_on_records(self):
        self.assertEqual(parse_csv(catalogue.tools_csv([]))[0], TOOL_COLUMNS)
        self.assertEqual(parse_csv(catalogue.resources_csv([]))[0], RESOURCE_COLUMNS)


class ExportCommandTests(ExportTestCase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "exports"

    def run_export(self, *args):
        out = io.StringIO()
        call_command("export_catalogue", *args, "--output-dir", str(self.dir), stdout=out)
        return out.getvalue()

    def test_writes_the_three_files(self):
        output = self.run_export("--version", "v1.2.3")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [
            "amrx-catalogue-v1.2.3.json", "amrx-resources-v1.2.3.csv", "amrx-tools-v1.2.3.csv",
        ])
        self.assertIn("Exported 4 tools, 1 resources and 4 categories for v1.2.3", output)

        written = json.loads((self.dir / "amrx-catalogue-v1.2.3.json").read_text(encoding="utf-8"))
        expected = self.export("v1.2.3")
        written.pop("generated_at"), expected.pop("generated_at")
        self.assertEqual(written, expected)

        tools_text = (self.dir / "amrx-tools-v1.2.3.csv").read_bytes().decode("utf-8")
        self.assertEqual(parse_csv(tools_text)[0], TOOL_COLUMNS)
        self.assertIn("Université Paris Cité", tools_text)
        resources_text = (self.dir / "amrx-resources-v1.2.3.csv").read_bytes().decode("utf-8")
        self.assertEqual(parse_csv(resources_text)[0], RESOURCE_COLUMNS)

    def test_version_option_replaces_djangos(self):
        self.run_export("--version=0.11.0")
        self.assertTrue((self.dir / "amrx-catalogue-0.11.0.json").exists())

    def test_version_is_required_and_checked(self):
        with self.assertRaises(CommandError):
            self.run_export()
        for bad in ["../secret", "v1/2", "latest", "", "v1.0.0 2"]:
            with self.assertRaises(CommandError, msg=bad):
                self.run_export("--version", bad)
        self.assertFalse(self.dir.exists())

    def test_existing_release_is_not_overwritten_without_force(self):
        self.run_export("--version", "v1.2.3")
        path = self.dir / "amrx-catalogue-v1.2.3.json"
        path.write_text("published", encoding="utf-8")
        with self.assertRaisesMessage(CommandError, "already exist"):
            self.run_export("--version", "v1.2.3")
        self.assertEqual(path.read_text(encoding="utf-8"), "published")
        self.run_export("--version", "v1.2.3", "--force")
        self.assertNotEqual(path.read_text(encoding="utf-8"), "published")

    def test_refuses_to_export_email_addresses(self):
        Tool.objects.filter(slug="resfinder").update(description="Contact jane.doe@example.ac.uk for access")
        with self.assertRaisesMessage(CommandError, "tools/resfinder: jane.doe@example.ac.uk"):
            self.run_export("--version", "v1.2.3")
        self.assertFalse(self.dir.exists())


class ExportEndpointTests(ExportTestCase):
    def test_latest_json_is_the_current_export(self):
        response = self.client.get("/api/v1/export/latest.json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/json; charset=utf-8")
        served = response.json()
        self.assertEqual(served["release"], "latest")
        expected = self.export("latest")
        served.pop("generated_at"), expected.pop("generated_at")
        self.assertEqual(served, expected)

    def test_latest_csv_is_the_tools_csv(self):
        response = self.client.get("/api/v1/export/latest.csv")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn('filename="amrx-tools-latest.csv"', response["Content-Disposition"])
        text = response.content.decode("utf-8")
        self.assertEqual(text, catalogue.tools_csv(self.export()["tools"]))
        self.assertEqual(parse_csv(text)[0], TOOL_COLUMNS)

    def test_accept_header_does_not_cause_406(self):
        for url, accept in [("/api/v1/export/latest.csv", "text/csv"), ("/api/v1/export/latest.json", "text/html")]:
            self.assertEqual(self.client.get(url, headers={"accept": accept}).status_code, 200, url)

    def test_exports_are_cached_for_an_hour(self):
        response = self.client.get("/api/v1/export/latest.json")
        self.assertIn("max-age=3600", response["Cache-Control"])
        with mock.patch.object(Tool.public, "get_queryset", side_effect=AssertionError("not cached")):
            self.assertEqual(self.client.get("/api/v1/export/latest.json").status_code, 200)

    def test_exports_are_throttled_with_json_errors(self):
        rates = {"api_burst": "1/minute", "api_sustained": "1000/day"}
        with mock.patch.object(BurstRateThrottle, "THROTTLE_RATES", rates):
            caches["api"].clear()
            self.client.get("/api/v1/export/latest.csv", headers={"x-real-ip": "192.0.2.50"})
            response = self.client.get("/api/v1/export/latest.csv", headers={"x-real-ip": "192.0.2.50"})
        self.assertEqual(response.status_code, 429)
        self.assertIn("Retry-After", response)
        self.assertIn("detail", response.json())

    def test_exports_send_cors_headers_and_are_read_only(self):
        response = self.client.get("/api/v1/export/latest.json", headers={"origin": "https://example.org"})
        self.assertEqual(response["Access-Control-Allow-Origin"], "*")
        self.assertEqual(self.client.post("/api/v1/export/latest.json").status_code, 405)

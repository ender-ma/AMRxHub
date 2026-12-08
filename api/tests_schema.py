"""Tests for the OpenAPI schema, its documentation pages and docs/API.md."""
import re
import tempfile
from pathlib import Path
from unittest import mock

import yaml
from django.conf import settings
from django.core.cache import caches
from django.core.management import call_command
from django.test import TestCase

from api.throttling import BurstRateThrottle

ROOT = Path(settings.BASE_DIR)
REGENERATE = "python manage.py spectacular --file openapi.yaml --validate --fail-on-warn"


def normalise(text):
    return text.replace("\r\n", "\n")  # Windows checkouts may have CRLF line endings


class CommittedSchemaTests(TestCase):
    def test_openapi_yaml_is_up_to_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / "openapi.yaml"
            # --validate and --fail-on-warn, exactly as the committed file is made
            call_command("spectacular", file=str(fresh), validate=True, fail_on_warn=True)
            expected = normalise(fresh.read_text(encoding="utf-8"))
        committed = normalise((ROOT / "openapi.yaml").read_text(encoding="utf-8"))
        self.assertEqual(committed, expected, f"openapi.yaml is out of date. Regenerate it with: {REGENERATE}")


class SchemaContentTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.schema = yaml.safe_load((ROOT / "openapi.yaml").read_text(encoding="utf-8"))
        cls.operations = {
            (path, method): operation
            for path, methods in cls.schema["paths"].items()
            for method, operation in methods.items()
        }

    def test_info(self):
        info = self.schema["info"]
        self.assertEqual(info["title"], "AMRx Hub API")
        self.assertEqual(info["version"], "v1")
        self.assertIn(settings.METADATA_LICENCE, info["license"]["name"])
        self.assertTrue(info["contact"]["email"])

    def test_only_the_public_api_is_documented_and_only_get(self):
        self.assertEqual(sorted(self.schema["paths"]), [
            "/api/v1/categories/", "/api/v1/categories/{slug}/",
            "/api/v1/export/latest.csv", "/api/v1/export/latest.json",
            "/api/v1/organisms/", "/api/v1/organisms/{slug}/", "/api/v1/resources/",
            "/api/v1/resources/{slug}/", "/api/v1/tools/", "/api/v1/tools/{slug}/",
        ])
        self.assertEqual({method for _, method in self.operations}, {"get"})

    def test_every_parameter_is_described(self):
        expected = {
            "/api/v1/tools/": {"organism", "category", "tool_type", "search", "page", "page_size"},
            "/api/v1/resources/": {"category", "search", "page", "page_size"},
            "/api/v1/categories/": {"page", "page_size"},
            "/api/v1/organisms/": {"page", "page_size"},
        }
        for (path, _), operation in self.operations.items():
            parameters = operation.get("parameters", [])
            for parameter in parameters:
                self.assertGreater(len(parameter.get("description", "")), 20, (path, parameter["name"]))
            if path in expected:
                self.assertEqual({p["name"] for p in parameters}, expected[path], path)

    def test_every_operation_documents_429(self):
        for key, operation in self.operations.items():
            self.assertIn("429", operation["responses"], key)
            self.assertIn("Retry-After", operation["responses"]["429"]["description"], key)

    def test_no_left_out_field_is_in_the_schema(self):
        properties = set()
        for component in self.schema["components"]["schemas"].values():
            properties |= set(component.get("properties", {}))
        from api.tests import FORBIDDEN_KEYS
        self.assertFalse(FORBIDDEN_KEYS & properties)


class SchemaEndpointTests(TestCase):
    def setUp(self):
        caches["api"].clear()

    def test_schema_endpoint_matches_committed_file(self):
        response = self.client.get("/api/v1/schema/")
        self.assertEqual(response.status_code, 200)
        served = yaml.safe_load(response.content)
        committed = yaml.safe_load((ROOT / "openapi.yaml").read_text(encoding="utf-8"))
        self.assertEqual(served, committed)

    def test_schema_endpoint_is_throttled(self):
        rates = {"api_burst": "1/minute", "api_sustained": "1000/day"}
        with mock.patch.object(BurstRateThrottle, "THROTTLE_RATES", rates):
            self.assertEqual(self.client.get("/api/v1/schema/", headers={"x-real-ip": "192.0.2.7"}).status_code, 200)
            response = self.client.get("/api/v1/schema/", headers={"x-real-ip": "192.0.2.7"})
        self.assertEqual(response.status_code, 429)
        self.assertIn("Retry-After", response)

    def test_docs_pages_load_their_files_from_this_site_only(self):
        for url, asset in [
            ("/api/v1/docs/", "drf_spectacular_sidecar/swagger-ui-dist/swagger-ui-bundle.js"),
            ("/api/v1/redoc/", "drf_spectacular_sidecar/redoc/bundles/redoc.standalone.js"),
        ]:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            body = response.content.decode()
            self.assertIn(f"/static/{asset}", body, url)
            external = re.findall(r'(?:src|href)="(https?://[^"]+)"', body)
            self.assertEqual(external, [], url)

    def test_not_found_does_not_name_the_model(self):
        for url in ["/api/v1/tools/nope/", "/api/v1/resources/nope/", "/api/v1/categories/nope/"]:
            response = self.client.get(url, headers={"accept": "application/json"})
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), {"detail": "Not found."})


class APIDocTests(TestCase):
    def test_docs_state_the_metadata_licence_from_settings(self):
        text = (ROOT / "docs" / "API.md").read_text(encoding="utf-8")
        self.assertIn(f"Current licence: {settings.METADATA_LICENCE}\n", normalise(text))

    def test_docs_cover_every_parameter_and_endpoint(self):
        text = (ROOT / "docs" / "API.md").read_text(encoding="utf-8")
        for word in ["organism", "category", "tool_type", "search", "page_size", "Retry-After",
                     "/api/v1/tools/", "/api/v1/resources/", "/api/v1/categories/", "/api/v1/organisms/",
                     "https://amrxhub.helixbiogeninstitute.org/api/v1/"]:
            self.assertIn(word, text)

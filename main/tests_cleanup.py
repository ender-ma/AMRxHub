"""Phase 4: dead code, unused packages, CSP report-only."""
import importlib
import json
from pathlib import Path

from django.conf import settings
from django.test import Client, TestCase
from django.urls import NoReverseMatch, reverse

import tools.views


class DeadCodeTests(TestCase):
    def test_unused_tool_views_are_gone(self):
        for name in ('my_view', 'history_delete', 'ToolDetailView', 'use_tool', 'workflow', 'admin_dashboard'):
            self.assertFalse(hasattr(tools.views, name), name)
        with self.assertRaises(NoReverseMatch):
            reverse('tools:admin_dashboard')
        self.assertEqual(self.client.get('/tools/admin-dashboard/').status_code, 404)

    def test_channels_removed_and_asgi_works(self):
        self.assertNotIn('channels', settings.INSTALLED_APPS)
        self.assertFalse(hasattr(settings, 'CHANNEL_LAYERS'))
        requirements = (Path(settings.BASE_DIR) / 'requirements.txt').read_text()
        self.assertNotIn('channels==', requirements)
        asgi = importlib.import_module('main.asgi')
        self.assertTrue(callable(asgi.application))

    def test_virtualenvs_are_ignored(self):
        gitignore = (Path(settings.BASE_DIR) / '.gitignore').read_text().splitlines()
        self.assertIn('.venv/', gitignore)
        self.assertIn('venv/', gitignore)


class ContentSecurityPolicyTests(TestCase):
    def test_report_only_header(self):
        response = self.client.get(reverse('home'))
        self.assertNotIn('Content-Security-Policy', response.headers)  # nothing is enforced yet
        policy = response['Content-Security-Policy-Report-Only']
        self.assertIn('connect-src \'self\' https://cloud.umami.is https://gateway.umami.is', policy)
        for part in ("default-src 'self'", "'unsafe-inline'", 'https://cloud.umami.is', 'report-uri /csp-report/',
                     "frame-ancestors 'none'", 'https://accounts.google.com'):
            self.assertIn(part, policy)

    def test_report_is_logged_without_query_strings(self):
        client = Client(enforce_csrf_checks=True)  # browsers send no CSRF token
        report = {'csp-report': {
            'document-uri': 'https://amrxhub.helixbiogeninstitute.org/auth/reset/abc/token-123/?email=a@b.com',
            'effective-directive': 'script-src-elem',
            'blocked-uri': 'https://evil.example/x.js?session=secret',
        }}
        with self.assertLogs('csp', level='WARNING') as logs:
            response = client.post(reverse('csp_report'), json.dumps(report), content_type='application/csp-report')
        self.assertEqual(response.status_code, 204)
        line = logs.output[0]
        self.assertIn('script-src-elem blocked https://evil.example/x.js', line)
        self.assertNotIn('secret', line)
        self.assertNotIn('a@b.com', line)

    def test_bad_or_oversized_reports(self):
        self.assertEqual(self.client.post(reverse('csp_report'), 'not json', content_type='application/json').status_code, 400)
        big = json.dumps({'csp-report': {'blocked-uri': 'x' * 20_000}})
        with self.assertNoLogs('csp', level='WARNING'):
            self.assertEqual(self.client.post(reverse('csp_report'), big, content_type='application/json').status_code, 204)
        self.assertEqual(self.client.get(reverse('csp_report')).status_code, 405)

    def test_reports_are_rate_limited(self):
        report = json.dumps({'csp-report': {'blocked-uri': 'inline', 'effective-directive': 'script-src'}})
        with self.assertLogs('csp', level='WARNING') as logs:
            for _ in range(65):
                self.client.post(reverse('csp_report'), report, content_type='application/csp-report')
        self.assertEqual(len(logs.output), 60)

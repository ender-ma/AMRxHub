import tempfile
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from . import release_notes
from .version import get_version

CHANGELOG = """# Changelog

All notable changes are listed here.

## [Unreleased]

### Added
- Release notes on the site.

## [0.10.4] - 2026-12-01

### Fixed
- Link checker timeouts. See [the docs](https://docs.example.org/linkcheck) and [our API](https://amrx.test/api/v1/).

## v0.10.3 (2026-11-20)

- Smaller fixes.

## 0.9.5

- First archived release.
"""


@override_settings(SITE_BASE_URL="https://amrx.test")
class ReleaseNotesTestCase(TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "CHANGELOG.md"
        patcher = mock.patch.object(release_notes, "CHANGELOG_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        release_notes.load.cache_clear()
        self.addCleanup(release_notes.load.cache_clear)

    def write(self, text):
        self.path.write_text(text, encoding="utf-8")
        release_notes.load.cache_clear()

    def page(self):
        return self.client.get(reverse("release_notes"))


class PageTests(ReleaseNotesTestCase):
    def test_versions_with_anchors_and_list(self):
        self.write(CHANGELOG)
        page = self.page()
        self.assertEqual(page.status_code, 200)
        for anchor in ("v0-10-4", "v0-10-3", "v0-9-5"):
            self.assertContains(page, f'id="{anchor}"')
            self.assertContains(page, f'href="#{anchor}"')
        self.assertContains(page, '<h2 id="unreleased">Latest changes, not yet in a numbered release</h2>', html=True)
        self.assertContains(page, 'href="#unreleased"')
        self.assertContains(page, "Version 0.10.4</a> (2026-12-01)")
        self.assertContains(page, "Current version 0.10.4")
        self.assertNotContains(page, "<h1>Changelog</h1>")  # the page has its own title
        self.assertContains(page, "Link checker timeouts.")

    def test_versions_parsed_in_order(self):
        self.write(CHANGELOG)
        notes = release_notes.load()
        self.assertEqual([v.anchor for v in notes.versions], ["unreleased", "v0-10-4", "v0-10-3", "v0-9-5"])
        self.assertEqual(notes.latest_version, "0.10.4")

    def test_raw_html_and_javascript_links_are_not_live(self):
        self.write("## 1.0.0\n\n<script>alert(1)</script>\n\n<b onclick=\"steal()\">bold</b>\n\n"
                   "[click me](javascript:alert(1)) and [data](data:text/html;base64,PHNjcmlwdD4=)\n\n"
                   "<img src=x onerror=alert(2)>\n")
        page = self.page()
        content = page.content.decode().split('class="blog-content release-notes"')[1].split('<footer')[0]  # the file only
        self.assertNotIn("<script>alert(1)", content)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", content)
        self.assertNotIn("<b onclick", content)
        self.assertNotIn('href="javascript:', content)
        self.assertNotIn('href="data:', content)
        self.assertNotIn("<img src=x", content)

    def test_other_sites_open_in_a_new_tab(self):
        self.write(CHANGELOG)
        page = self.page()
        self.assertContains(page, '<a href="https://docs.example.org/linkcheck" target="_blank" rel="noopener">')
        self.assertContains(page, '<a href="https://amrx.test/api/v1/">')

    def test_missing_file(self):
        page = self.page()  # nothing written
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Release notes aren't available right now")
        self.assertEqual(get_version(), "")

    def test_unreadable_file(self):
        self.path.write_bytes(b"\xff\xfe\xfa not utf-8")
        release_notes.load.cache_clear()
        self.assertContains(self.page(), "Release notes aren't available right now")

    def test_read_once_per_process(self):
        self.write(CHANGELOG)
        release_notes.load()
        self.path.write_text("## 9.9.9\n", encoding="utf-8")  # not cleared: still the cached copy
        self.assertEqual(get_version(), "0.10.4")


class LinkTests(ReleaseNotesTestCase):
    def test_footer_shows_version_and_link(self):
        self.write(CHANGELOG)
        page = self.client.get(reverse("about"))
        self.assertContains(page, "Version 0.10.4 · <a href=\"/release-notes/\">Release notes</a>")

    def test_footer_without_a_numbered_release(self):
        page = self.client.get(reverse("about"))
        self.assertContains(page, "All rights reserved.\n            · <a href=\"/release-notes/\">Release notes</a>")
        self.assertNotContains(page, "· Version")

    def test_about_and_policy_pages_link_to_it(self):
        self.assertContains(self.client.get(reverse("about")), "our <a href=\"/release-notes/\">release notes</a>")
        self.assertContains(self.client.get(reverse("curation_policy")),
                            '<a href="/release-notes/">Release notes</a>')

    def test_sitemap(self):
        self.assertContains(self.client.get("/sitemap.xml"), "/release-notes/</loc>")

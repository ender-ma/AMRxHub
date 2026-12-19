"""The release notes page (roadmap 13.2): CHANGELOG.md rendered as HTML.

The file is read and rendered once per process, then cached; a deploy starts
new processes, so a new release shows straight away. Raw HTML in the file is
not rendered (markdown-it's "html" option is off), and markdown-it refuses
javascript:, vbscript:, file: and data: links, so nothing in the file can
inject markup or scripts.

Version headings ("## [0.10.4] - 2026-12-01", "## v0.10.4" or "## 0.10.4") get
an anchor such as #v0-10-4 and are shown as "Version 0.10.4 (2026-12-01)". "## Unreleased" gets #unreleased and the label
"Latest changes, not yet in a numbered release".
"""
import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from urllib.parse import urlsplit

from django.conf import settings
from markdown_it import MarkdownIt

logger = logging.getLogger(__name__)

CHANGELOG_PATH = settings.BASE_DIR / "CHANGELOG.md"
UNRELEASED_LABEL = "Latest changes, not yet in a numbered release"
VERSION = re.compile(r"\bv?(\d+\.\d+(?:\.\d+)?(?:[-+][0-9A-Za-z.]+)?)\b")
DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


@dataclass
class Version:
    label: str
    anchor: str
    date: str = ""


@dataclass
class ReleaseNotes:
    html: str = ""
    versions: list = field(default_factory=list)  # newest first, as in the file
    available: bool = True

    @property
    def latest_version(self):
        """The newest numbered release, such as '0.10.4', or ''."""
        return next((version.label for version in self.versions if version.anchor != "unreleased"), "")


def anchor_for(version):
    return "v" + re.sub(r"[^0-9A-Za-z]+", "-", version).strip("-").lower()


def site_host():
    return urlsplit(getattr(settings, "SITE_BASE_URL", "") or "").netloc.lower()


def render(text):
    md = MarkdownIt("commonmark", {"html": False}).enable("table")
    tokens = md.parse(text)
    versions = []
    own_host = site_host()

    # The page has its own title, so drop the file's "# Changelog" heading
    if len(tokens) >= 3 and tokens[0].type == "heading_open" and tokens[0].tag == "h1":
        tokens = tokens[3:]

    for index, token in enumerate(tokens):
        if token.type == "heading_open" and token.tag == "h2":
            inline = tokens[index + 1]
            source = inline.content
            if source.strip().strip("[]").strip().lower().startswith("unreleased"):
                token.attrSet("id", "unreleased")
                inline.children = md.parseInline(UNRELEASED_LABEL)[0].children
                versions.append(Version(UNRELEASED_LABEL, "unreleased"))
                continue
            match = VERSION.search(source)
            if match:
                anchor = anchor_for(match.group(1))
                token.attrSet("id", anchor)
                date = DATE.search(source)
                version = Version(match.group(1), anchor, date.group(1) if date else "")
                versions.append(version)
                # Show every version heading the same way, whatever format the file uses
                heading = f"Version {version.label}" + (f" ({version.date})" if version.date else "")
                inline.children = md.parseInline(heading)[0].children
        if token.type == "inline":
            for child in token.children or []:
                if child.type == "link_open":
                    host = urlsplit(child.attrGet("href") or "").netloc.lower()
                    if host and host != own_host:  # another site: open in a new tab
                        child.attrSet("target", "_blank")
                        child.attrSet("rel", "noopener")

    html = md.renderer.render(tokens, md.options, {})
    return ReleaseNotes(html=html, versions=versions)


@lru_cache(maxsize=1)
def load():
    """The rendered release notes, read once per process."""
    try:
        text = CHANGELOG_PATH.read_text(encoding="utf-8")
        return render(text)
    except Exception:  # missing, unreadable or undecodable: the page says so instead of failing
        logger.warning("Release notes unavailable: could not read or render %s", CHANGELOG_PATH, exc_info=True)
        return ReleaseNotes(available=False)

"""Finding listings that a new suggestion may duplicate.

Compares against every tool and resource in any status (so open submissions,
which are Pending Review records, are included): by normalised URL, and by
name or title ignoring case.
"""
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit

from django.urls import reverse

from resources.models import ResourceItem
from tools.models import Tool


def normalise_url(url):
    """A comparable form of a URL: no scheme, lower-case host without www.,
    no trailing slash, #fragment or utm_* parameters."""
    if not url:
        return ""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if parts.port:
        host = f"{host}:{parts.port}"
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                       if not k.lower().startswith("utm_")])
    path = parts.path.rstrip("/")
    return f"{host}{path}" + (f"?{query}" if query else "")


@dataclass(frozen=True)
class Match:
    kind: str  # "tool" or "resource"
    pk: int
    name: str
    approval_status: str
    is_active: bool

    @property
    def is_public(self):
        return self.approval_status == "approved" and self.is_active

    @property
    def public_url(self):
        if not self.is_public:
            return ""
        route = "tools:tool_detail" if self.kind == "tool" else "resources:resource_detail"
        return reverse(route, args=[self.pk])


def find_duplicates(name, url, exclude=None):
    """Listings whose URL or name matches. `exclude` is the record being edited."""
    target_url = normalise_url(url)
    target_name = (name or "").strip().casefold()
    if not target_url and not target_name:
        return []
    sources = [
        ("tool", Tool.objects.values_list("pk", "name", "url", "approval_status", "is_active")),
        ("resource", ResourceItem.objects.values_list("pk", "title", "link", "approval_status", "is_active")),
    ]
    matches = []
    for kind, rows in sources:
        model = Tool if kind == "tool" else ResourceItem
        for pk, row_name, row_url, status, active in rows:
            if exclude is not None and isinstance(exclude, model) and exclude.pk == pk:
                continue
            same_url = target_url and normalise_url(row_url) == target_url
            same_name = target_name and (row_name or "").strip().casefold() == target_name
            if same_url or same_name:
                matches.append(Match(kind, pk, row_name, status, active))
    return matches

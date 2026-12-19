"""The site's release version, in one place.

It is read from the newest numbered heading in CHANGELOG.md rather than
written here, so it never goes stale: moving the "Unreleased" items into a new
version heading at release time (see RELEASING.md) updates it everywhere.
Empty when there is no changelog or no numbered release yet.

This is the site's release, not the public API's version (settings.API_VERSION,
"v1"), and not the archived Zenodo citation in CITATION.cff.
"""
from .release_notes import load


def get_version():
    return load().latest_version

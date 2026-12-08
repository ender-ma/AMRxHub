"""Unique slugs for catalogue records.

Slugs are the public identifiers in the API (/api/v1/tools/<slug>/), so once
set they never change, even if the record is renamed. Tool categories and
resource categories share one URL space (/api/v1/categories/<slug>/), so a
category slug must not be used by either kind of category.
"""
import re

from django.apps import apps
from django.utils.text import slugify

# Dashes, slashes and full stops separate words ("2026–2036", "WHO/FAO",
# "ResFinder 4.0"); slugify would otherwise run the words together.
SEPARATORS = re.compile(r"[\u2010-\u2015/.]")


def unique_slug(text, max_length, is_taken, fallback):
    """Slugify `text` and add -2, -3, ... until `is_taken(slug)` is False."""
    base = slugify(SEPARATORS.sub(" ", text))[:max_length].strip("-") or fallback
    slug, n = base, 2
    while is_taken(slug):
        suffix = f"-{n}"
        slug = f"{base[:max_length - len(suffix)].rstrip('-')}{suffix}"
        n += 1
    return slug


def category_slug_taken(slug, instance):
    """True if a tool or resource category other than `instance` uses `slug`."""
    for label in ("tools.ToolCategory", "resources.ResourceCategory"):
        qs = apps.get_model(label).objects.filter(slug=slug)
        if isinstance(instance, apps.get_model(label)) and instance.pk:
            qs = qs.exclude(pk=instance.pk)
        if qs.exists():
            return True
    return False

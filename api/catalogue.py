"""The catalogue export (task 7.4), built from the same sources as the API.

The export uses the API's `public` querysets and serializers, so the two
can't disagree: a field left out of the API is left out of the export too.
Records are sorted by slug, so the files for two releases diff cleanly.

Used by `manage.py export_catalogue` and by /api/v1/export/latest.json and
/api/v1/export/latest.csv.

No personal data: the serializers carry nothing about the users who added,
approved or edited a record. The one exception is `suggested_by_name`, the
"Suggested by" credit (task 3.3), which is set only when the person who
suggested a listing agreed to be credited, and is never an email address.
"""
import csv
import io
import json
import re
from datetime import timezone as dt_timezone

from django.conf import settings
from django.db.models import Count, Q
from django.utils import timezone

from resources.models import ResourceCategory, ResourceItem
from tools.models import Tool, ToolCategory

from .serializers import CategorySerializer, ResourceSerializer, ToolSerializer

PUBLIC_TOOL = Q(tools__approval_status="approved", tools__is_active=True)
PUBLIC_RESOURCE = Q(items__approval_status="approved", items__is_active=True)

LIST_SEPARATOR = "; "
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def public_tool_categories():
    return ToolCategory.public.annotate(record_count=Count("tools", filter=PUBLIC_TOOL))


def public_resource_categories():
    return ResourceCategory.public.annotate(record_count=Count("items", filter=PUBLIC_RESOURCE))


def tool_records():
    return ToolSerializer(Tool.public.order_by("slug"), many=True).data


def resource_records():
    return ResourceSerializer(ResourceItem.public.order_by("slug"), many=True).data


def category_records():
    # Slugs are unique across both kinds of category (main/slugs.py)
    categories = sorted([*public_tool_categories(), *public_resource_categories()], key=lambda c: c.slug)
    return CategorySerializer(categories, many=True).data


def utc_timestamp(moment=None):
    moment = (moment or timezone.now()).astimezone(dt_timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def build_catalogue(release, generated_at=None):
    """The whole public catalogue: a header, then categories, tools and resources."""
    categories, tools, resources = category_records(), tool_records(), resource_records()
    return {
        "release": release,
        "generated_at": utc_timestamp(generated_at),
        "licence": settings.METADATA_LICENCE,
        "api_version": settings.API_VERSION,
        "counts": {"categories": len(categories), "tools": len(tools), "resources": len(resources)},
        "categories": categories,
        "tools": tools,
        "resources": resources,
    }


def catalogue_json(catalogue):
    return json.dumps(catalogue, ensure_ascii=False, indent=2) + "\n"


# --- CSV ---------------------------------------------------------------------

def column_name(parent, child):
    """`category` + `slug` -> `category_slug`; `category` + `category_type` -> `category_type`."""
    return child if child.startswith(f"{parent}_") else f"{parent}_{child}"


def csv_columns(serializer_class):
    """Column names, in serializer order; nested fields become `category_slug` and so on."""
    columns = []
    for name, field in serializer_class().fields.items():
        if hasattr(field, "fields"):  # a nested serializer, such as the category
            columns += [column_name(name, child) for child in field.fields]
        else:
            columns.append(name)
    return columns


def flatten(record):
    row = {}
    for name, value in record.items():
        if isinstance(value, dict):
            for child, child_value in value.items():
                row[column_name(name, child)] = child_value
        else:
            row[name] = value
    return {
        name: LIST_SEPARATOR.join(value) if isinstance(value, list) else ("" if value is None else value)
        for name, value in row.items()
    }


def records_csv(records, serializer_class):
    """CSV text: a header row, then one row per record. Lists are joined with "; "."""
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=csv_columns(serializer_class))
    writer.writeheader()
    for record in records:
        writer.writerow(flatten(record))
    return out.getvalue()


def tools_csv(records):
    return records_csv(records, ToolSerializer)


def resources_csv(records):
    return records_csv(records, ResourceSerializer)


# --- Checks ------------------------------------------------------------------

def email_addresses(catalogue):
    """(section, slug, address) for every email address in the catalogue's text."""
    found = []
    for section in ("categories", "tools", "resources"):
        for record in catalogue[section]:
            for address in EMAIL.findall(json.dumps(record, ensure_ascii=False)):
                found.append((section, record["slug"], address))
    return found

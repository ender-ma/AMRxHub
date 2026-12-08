"""OpenAPI descriptions for the public API (drf-spectacular).

Every query parameter is described here explicitly, rather than left to what
drf-spectacular can infer, so the docs explain each one. openapi.yaml at the
repository root is generated from these; api/tests_schema.py fails if it is
out of date.
"""
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, inline_serializer
from rest_framework import serializers

from tools.models import Tool

from .serializers import CategorySerializer, ResourceSerializer, ToolSerializer

ErrorSerializer = inline_serializer(
    name="Error",
    fields={"detail": serializers.CharField(help_text="What went wrong.")},
)

THROTTLED = OpenApiResponse(
    response=ErrorSerializer,
    description=(
        "Too many requests. Each IP address may make 60 requests a minute and 5,000 a day "
        "(the defaults; the live limits may differ). The `Retry-After` header gives the number "
        "of seconds to wait before trying again."
    ),
)
NOT_FOUND = OpenApiResponse(
    response=ErrorSerializer,
    description="No public record has this slug. Records awaiting review, rejected or withdrawn are not public.",
)
BAD_FILTER = OpenApiResponse(
    response={"type": "object", "additionalProperties": {"type": "array", "items": {"type": "string"}}},
    description="A filter value is not allowed, for example an unknown `tool_type`. "
                "The body names each parameter with a list of messages.",
)

PAGE = OpenApiParameter(
    "page", OpenApiTypes.INT, OpenApiParameter.QUERY,
    description="Page number, starting at 1. Each list response gives the full URL of the "
                "`next` and `previous` pages, or null at either end.",
)
PAGE_SIZE = OpenApiParameter(
    "page_size", OpenApiTypes.INT, OpenApiParameter.QUERY,
    description="Records per page: 25 by default, at most 100. Larger values are reduced to 100.",
)
SLUG = OpenApiParameter(
    "slug", OpenApiTypes.STR, OpenApiParameter.PATH,
    description="The record's slug, as given in list responses. Slugs never change.",
)


def search(fields):
    return OpenApiParameter(
        "search", OpenApiTypes.STR, OpenApiParameter.QUERY,
        description=f"Words to look for, case-insensitively, in the {fields}. "
                    "Every word must match somewhere.",
    )


TOOL_PARAMETERS = [
    OpenApiParameter(
        "organism", OpenApiTypes.STR, OpenApiParameter.QUERY,
        description="Only tools for this organism: the slug of an organism-specific category, "
                    "from `/api/v1/organisms/` (for example `klebsiella-pneumoniae`). "
                    "A general-use category slug returns no tools.",
    ),
    OpenApiParameter(
        "category", OpenApiTypes.STR, OpenApiParameter.QUERY,
        description="Only tools in this category: the slug of any tool category, "
                    "organism-specific or general use, from `/api/v1/categories/`.",
    ),
    OpenApiParameter(
        "tool_type", OpenApiTypes.STR, OpenApiParameter.QUERY,
        enum=[value for value, _ in Tool.TOOL_TYPES],
        description="Only tools of this kind: "
                    + "; ".join(f"`{value}` ({label})" for value, label in Tool.TOOL_TYPES) + ".",
    ),
    search("name, short description and description"),
    PAGE,
    PAGE_SIZE,
]

RESOURCE_PARAMETERS = [
    OpenApiParameter(
        "category", OpenApiTypes.STR, OpenApiParameter.QUERY,
        description="Only resources in this category: the slug of a resource category "
                    "from `/api/v1/categories/`.",
    ),
    search("title and description"),
    PAGE,
    PAGE_SIZE,
]


EXPORT_JSON = OpenApiResponse(
    response=inline_serializer(
        name="CatalogueExport",
        fields={
            "release": serializers.CharField(help_text='"latest" here; the release number in archived files.'),
            "generated_at": serializers.CharField(help_text="When the export was made, in UTC (ISO 8601)."),
            "licence": serializers.CharField(help_text="Licence of the catalogue metadata."),
            "api_version": serializers.CharField(help_text="API version whose serializers built the export."),
            "counts": inline_serializer(
                name="CatalogueExportCounts",
                fields={
                    "categories": serializers.IntegerField(),
                    "tools": serializers.IntegerField(),
                    "resources": serializers.IntegerField(),
                },
            ),
            "categories": CategorySerializer(many=True),
            "tools": ToolSerializer(many=True),
            "resources": ResourceSerializer(many=True),
        },
    ),
    description="The whole public catalogue. Cached for up to an hour.",
)
EXPORT_CSV = OpenApiResponse(
    response=OpenApiTypes.STR,
    description="Every public tool as CSV, with a header row. Cached for up to an hour.",
)

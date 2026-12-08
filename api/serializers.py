"""Serializers for the public API (and, from task 7.4, the catalogue export).

Every field is listed explicitly. Never add approval status, rejection reason,
featured or sponsorship details, click counts, internal notes, anything about
the users who added, approved or edited a record, or file and image fields
(the rights to media haven't been checked yet). api/tests.py fails if any of
them appears in a response.
"""
from django.conf import settings
from django.urls import reverse
from rest_framework import serializers

from resources.models import ResourceItem
from tools.models import Tool, ToolCategory


def site_url(path):
    """Full URL of a page on the public site."""
    return f"{settings.SITE_BASE_URL}{path}"


def category_kind(category):
    return "tool" if isinstance(category, ToolCategory) else "resource"


def category_page_path(category):
    if isinstance(category, ToolCategory):
        return reverse("tools:category_tools", args=[category.pk])
    return reverse("resources:category_resources", args=[category.pk])


class CategorySummarySerializer(serializers.Serializer):
    """The category nested in each tool or resource."""

    slug = serializers.SlugField(read_only=True)
    name = serializers.CharField(read_only=True)
    kind = serializers.SerializerMethodField(help_text='"tool" or "resource".')
    category_type = serializers.SerializerMethodField(
        help_text='For tool categories, "organism" (organism-specific) or "general" (general use); '
                  "null for resource categories.",
    )

    def get_kind(self, category) -> str:
        return category_kind(category)

    def get_category_type(self, category) -> str | None:
        return getattr(category, "category_type", None)


class CategorySerializer(CategorySummarySerializer):
    """A tool or resource category, for /categories/ and /organisms/.

    Querysets must be annotated with `record_count` (see api/views.py).
    """

    description = serializers.CharField(read_only=True)
    detailed_description = serializers.SerializerMethodField(
        help_text="Longer description; empty for resource categories.",
    )
    record_count = serializers.IntegerField(
        read_only=True, help_text="Number of public tools or resources in the category.",
    )
    page_url = serializers.SerializerMethodField(help_text="The category's page on AMRx Hub.")

    def get_detailed_description(self, category) -> str:
        return getattr(category, "detailed_description", "")

    def get_page_url(self, category) -> str:
        return site_url(category_page_path(category))


class ToolSerializer(serializers.ModelSerializer):
    category = CategorySummarySerializer(read_only=True)
    tool_type_label = serializers.CharField(source="get_tool_type_display", read_only=True)
    licence = serializers.CharField(source="license", read_only=True)
    features = serializers.ListField(
        child=serializers.CharField(), source="get_features_list", read_only=True,
        help_text="Key features, one string per feature.",
    )
    page_url = serializers.SerializerMethodField(help_text="The tool's page on AMRx Hub.")

    class Meta:
        model = Tool
        fields = [
            "slug",
            "name",
            "short_description",
            "description",
            "tool_type",
            "tool_type_label",
            "url",
            "category",
            "institution",
            "author",
            "version",
            "licence",
            "requirements",
            "features",
            "created_at",
            "updated_at",
            "page_url",
        ]
        read_only_fields = fields
        extra_kwargs = {"url": {"help_text": "The tool's own website or download page."}}

    def get_page_url(self, tool) -> str:
        return site_url(reverse("tools:tool_detail", args=[tool.pk]))


class ResourceSerializer(serializers.ModelSerializer):
    category = CategorySummarySerializer(read_only=True)
    page_url = serializers.SerializerMethodField(help_text="The resource's page on AMRx Hub.")

    class Meta:
        model = ResourceItem
        fields = [
            "slug",
            "title",
            "description",
            "link",
            "category",
            "created_at",
            "updated_at",
            "page_url",
        ]
        read_only_fields = fields
        extra_kwargs = {"link": {"help_text": "Where the resource lives (may be empty)."}}

    def get_page_url(self, item) -> str:
        return site_url(reverse("resources:resource_detail", args=[item.pk]))


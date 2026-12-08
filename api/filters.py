import django_filters

from resources.models import ResourceItem
from tools.models import Tool


class ToolFilter(django_filters.FilterSet):
    organism = django_filters.CharFilter(
        method="filter_organism",
        help_text="Slug of an organism-specific tool category (see /api/v1/organisms/).",
    )
    category = django_filters.CharFilter(
        field_name="category__slug",
        help_text="Slug of a tool category (see /api/v1/categories/).",
    )
    tool_type = django_filters.ChoiceFilter(
        choices=Tool.TOOL_TYPES,
        help_text="Kind of tool: " + ", ".join(value for value, _ in Tool.TOOL_TYPES) + ".",
    )

    class Meta:
        model = Tool
        fields = ["organism", "category", "tool_type"]

    def filter_organism(self, queryset, name, value):
        return queryset.filter(category__slug=value, category__category_type="organism")


class ResourceFilter(django_filters.FilterSet):
    category = django_filters.CharFilter(
        field_name="category__slug",
        help_text="Slug of a resource category (see /api/v1/categories/).",
    )

    class Meta:
        model = ResourceItem
        fields = ["category"]

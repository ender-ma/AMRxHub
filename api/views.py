"""Public, read-only API: /api/v1/.

Records are read only through the `public` managers (approved, active, in an
active category). Lookups are by slug, never by database id. No
authentication: anyone may read, and only GET (and OPTIONS) are allowed.

Responses to list and retrieve are cached for API_CACHE_SECONDS in the "api"
cache. The cache sits inside the view, so a cached response still passes the
throttles first.
"""
from django.conf import settings
from django.db.models import Count, Q
from django.db.models.functions import Lower
from django.http import Http404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema, extend_schema_view
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView
from rest_framework import routers, viewsets
from rest_framework.exceptions import NotFound
from rest_framework.filters import SearchFilter
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer

from resources.models import ResourceCategory, ResourceItem
from tools.models import Tool, ToolCategory

from .filters import ResourceFilter, ToolFilter
from .pagination import APIPagination
from .renderers import PublicBrowsableAPIRenderer
from .schema import (
    BAD_FILTER, NOT_FOUND, PAGE, PAGE_SIZE, RESOURCE_PARAMETERS, SLUG, THROTTLED, TOOL_PARAMETERS,
)
from .serializers import CategorySerializer, ResourceSerializer, ToolSerializer
from .throttling import BurstRateThrottle, SustainedRateThrottle

PUBLIC_TOOL = Q(tools__approval_status="approved", tools__is_active=True)
PUBLIC_RESOURCE = Q(items__approval_status="approved", items__is_active=True)


def public_tool_categories():
    return ToolCategory.public.annotate(record_count=Count("tools", filter=PUBLIC_TOOL))


def public_resource_categories():
    return ResourceCategory.public.annotate(record_count=Count("items", filter=PUBLIC_RESOURCE))


api_cache = cache_page(settings.API_CACHE_SECONDS, cache=settings.API_CACHE_ALIAS)


class PublicAccessMixin:
    """No authentication, anyone may read, and the API's rate limits apply."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [BurstRateThrottle, SustainedRateThrottle]


class PublicAPIMixin(PublicAccessMixin):
    renderer_classes = [JSONRenderer, PublicBrowsableAPIRenderer]


class PublicAPIRootView(PublicAPIMixin, routers.APIRootView):
    """AMRx Hub public API, version 1. Read-only; no key needed."""


class PublicAPIViewSet(PublicAPIMixin, viewsets.ReadOnlyModelViewSet):
    pagination_class = APIPagination
    lookup_field = "slug"

    @method_decorator(api_cache)
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @method_decorator(api_cache)
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    def get_object(self):
        try:
            return super().get_object()
        except Http404:
            raise NotFound()  # "Not found.", without naming the model


def documented(tag, serializer, list_summary, retrieve_summary, list_parameters, filters=True):
    list_responses = {200: serializer, 400: BAD_FILTER, 429: THROTTLED}
    if not filters:
        del list_responses[400]
    return extend_schema_view(
        list=extend_schema(
            tags=[tag], summary=list_summary, parameters=list_parameters, responses=list_responses,
        ),
        retrieve=extend_schema(
            tags=[tag], summary=retrieve_summary, parameters=[SLUG],
            responses={200: serializer, 404: NOT_FOUND, 429: THROTTLED},
        ),
    )


@documented("Tools", ToolSerializer, "List tools", "Get one tool", TOOL_PARAMETERS)
class ToolViewSet(PublicAPIViewSet):
    """Approved tools in the AMRx Hub catalogue."""

    serializer_class = ToolSerializer
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_class = ToolFilter
    search_fields = ["name", "short_description", "description"]

    def get_queryset(self):
        return Tool.public.order_by(Lower("name"), "slug")


@documented("Resources", ResourceSerializer, "List resources", "Get one resource", RESOURCE_PARAMETERS)
class ResourceViewSet(PublicAPIViewSet):
    """Approved resources in the AMRx Hub catalogue."""

    serializer_class = ResourceSerializer
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_class = ResourceFilter
    search_fields = ["title", "description"]

    def get_queryset(self):
        return ResourceItem.public.order_by(Lower("title"), "slug")


@documented("Categories", CategorySerializer, "List tool and resource categories", "Get one category",
            [PAGE, PAGE_SIZE], filters=False)
class CategoryViewSet(PublicAPIViewSet):
    """Active tool and resource categories. `kind` says which."""

    serializer_class = CategorySerializer

    def get_queryset(self):
        categories = [*public_tool_categories(), *public_resource_categories()]
        return sorted(categories, key=lambda c: (c.name.lower(), c.slug))

    def get_object(self):
        # Slugs are unique across both kinds of category (main/slugs.py)
        slug = self.kwargs["slug"]
        category = (
            public_tool_categories().filter(slug=slug).first()
            or public_resource_categories().filter(slug=slug).first()
        )
        if category is None:
            raise Http404
        return category


@documented("Categories", CategorySerializer, "List organism-specific tool categories", "Get one organism category",
            [PAGE, PAGE_SIZE], filters=False)
class OrganismViewSet(PublicAPIViewSet):
    """Active organism-specific tool categories."""

    serializer_class = CategorySerializer

    def get_queryset(self):
        return public_tool_categories().filter(category_type="organism").order_by(Lower("name"), "slug")


# OpenAPI schema and its documentation pages. The UI files come from
# drf-spectacular-sidecar (static files), not a CDN.
@method_decorator(api_cache, name="get")
class SchemaView(PublicAccessMixin, SpectacularAPIView):
    pass


class SwaggerView(PublicAccessMixin, SpectacularSwaggerView):
    pass


class RedocView(PublicAccessMixin, SpectacularRedocView):
    template_name = "api/redoc.html"  # without Google Fonts

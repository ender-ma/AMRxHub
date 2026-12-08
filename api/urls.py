from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

app_name = "api"

router = DefaultRouter()
router.APIRootView = views.PublicAPIRootView
router.register("tools", views.ToolViewSet, basename="tool")
router.register("resources", views.ResourceViewSet, basename="resource")
router.register("categories", views.CategoryViewSet, basename="category")
router.register("organisms", views.OrganismViewSet, basename="organism")

urlpatterns = [
    path("schema/", views.SchemaView.as_view(), name="schema"),
    path("docs/", views.SwaggerView.as_view(url_name="api:schema"), name="docs"),
    path("redoc/", views.RedocView.as_view(url_name="api:schema"), name="redoc"),
    path("export/latest.json", views.LatestExportJSONView.as_view(), name="export-json"),
    path("export/latest.csv", views.LatestExportCSVView.as_view(), name="export-csv"),
    *router.urls,
]

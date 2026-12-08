from rest_framework.routers import DefaultRouter

from . import views

app_name = "api"

router = DefaultRouter()
router.APIRootView = views.PublicAPIRootView
router.register("tools", views.ToolViewSet, basename="tool")
router.register("resources", views.ResourceViewSet, basename="resource")
router.register("categories", views.CategoryViewSet, basename="category")
router.register("organisms", views.OrganismViewSet, basename="organism")

urlpatterns = router.urls

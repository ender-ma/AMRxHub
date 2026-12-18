from django.urls import path

from . import views

app_name = "feedback"

urlpatterns = [
    path("flag/<str:kind>/<int:pk>/", views.flag_listing, name="flag_listing"),
]

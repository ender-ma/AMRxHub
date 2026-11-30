from django.urls import path

from . import views

app_name = "cookie_consent"

urlpatterns = [
    path("", views.record_consent, name="record"),
]

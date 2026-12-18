from django.urls import path

from . import suggest_views, views

app_name = "feedback"

urlpatterns = [
    path("flag/<str:kind>/<int:pk>/", views.flag_listing, name="flag_listing"),

    # Suggest a tool or resource (roadmap 3.1)
    path("suggest/", suggest_views.start, name="suggest_start"),
    path("suggest/thanks/<int:pk>/", suggest_views.suggest_thanks, name="suggest_thanks"),
    path("suggest/<str:kind>/", suggest_views.suggest_form, name="suggest_form"),
    path("suggest/<str:kind>/preview/", suggest_views.suggest_preview, name="suggest_preview"),

    # The submitter's own submissions
    path("account/submissions/", suggest_views.my_submissions, name="my_submissions"),
    path("account/submissions/<int:pk>/", suggest_views.submission_detail, name="submission_detail"),
    path("account/submissions/<int:pk>/edit/", suggest_views.submission_edit, name="submission_edit"),
    path("account/submissions/<int:pk>/withdraw/", suggest_views.submission_withdraw, name="submission_withdraw"),
    path("account/submissions/<int:pk>/remove-credit/", suggest_views.submission_remove_credit,
         name="submission_remove_credit"),
    path("account/submissions/<int:pk>/send-back/", suggest_views.submission_send_back,
         name="submission_send_back"),
]

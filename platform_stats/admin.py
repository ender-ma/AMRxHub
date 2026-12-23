from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path

from .forms import OverlapError, UploadForm, coverage, initial_countries_text
from .models import AnalyticsUpload, PlatformStat
from .stats import all_stats, compact

TEMPLATE_CSV = "country,visitors\nNigeria,1234\nGhana,567\nGB,89\n"


@admin.register(PlatformStat)
class PlatformStatAdmin(admin.ModelAdmin):
    list_display = ("label", "show_on_site", "mode", "displayed", "automatic_value", "adjustment", "calculated_at")
    list_editable = ("show_on_site",)
    fields = ("label", "source", "show_on_site", "mode", "automatic_value", "adjustment", "manual_value",
              "calculated_at", "note")
    readonly_fields = ("label", "source", "automatic_value", "calculated_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        all_stats()  # refreshes the automatic values when the cache has expired
        return super().changelist_view(request, extra_context)

    @admin.display(description="Displayed value")
    def displayed(self, obj):
        value = obj.displayed_value()
        return f"{value:,} ({compact(value)})"


@admin.register(AnalyticsUpload)
class AnalyticsUploadAdmin(admin.ModelAdmin):
    list_display = ("period", "page_views", "visitors", "country_count", "uploaded_by_name", "uploaded_at")
    change_list_template = "admin/platform_stats/analyticsupload/change_list.html"

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(country_count=Count("countries")).select_related("uploaded_by")

    @admin.display(description="Period", ordering="period_start")
    def period(self, obj):
        return str(obj)

    @admin.display(description="Countries", ordering="country_count")
    def country_count(self, obj):
        return obj.country_count

    @admin.display(description="Uploaded by")
    def uploaded_by_name(self, obj):
        user = obj.uploaded_by
        return (user.get_full_name() or "Staff member") if user else "—"

    def get_urls(self):
        return [
            path("template.csv", self.admin_site.admin_view(self.template_csv),
                 name="platform_stats_analyticsupload_template"),
        ] + super().get_urls()

    def template_csv(self, request):
        response = HttpResponse(TEMPLATE_CSV, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="analytics-countries-template.csv"'
        return response

    def changelist_view(self, request, extra_context=None):
        covered = coverage(AnalyticsUpload.objects.all())
        return super().changelist_view(request, {**(extra_context or {}), "coverage": covered})

    def add_view(self, request, form_url="", extra_context=None):
        if not self.has_add_permission(request):
            raise PermissionDenied
        return self.upload_view(request, AnalyticsUpload())

    def change_view(self, request, object_id, form_url="", extra_context=None):
        upload = get_object_or_404(AnalyticsUpload, pk=object_id)
        if not self.has_change_permission(request, upload):
            return super().change_view(request, object_id, form_url, extra_context)  # read-only view
        return self.upload_view(request, upload)

    def upload_view(self, request, upload):
        """Form -> checks -> preview -> confirm, for a new upload or an edit."""
        editing = upload.pk is not None
        context = {**self.admin_site.each_context(request), "opts": self.model._meta, "upload": upload,
                   "editing": editing, "has_view_permission": True,
                   "title": f"Edit analytics figures: {upload}" if editing else "Upload analytics figures"}
        render = lambda name, **extra: TemplateResponse(  # noqa: E731
            request, f"admin/platform_stats/analyticsupload/{name}.html", {**context, **extra})

        if request.method != "POST":
            initial = {"countries_text": initial_countries_text(upload)} if editing else {}
            return render("upload", form=UploadForm(instance=upload, initial=initial))

        stage = request.POST.get("stage", "check")
        if stage == "back":
            return render("upload", form=UploadForm(instance=upload, initial=request.POST.dict()))
        form = UploadForm(request.POST, request.FILES, instance=upload)
        if not form.is_valid():
            return render("upload", form=form)
        if stage == "check":
            return render("preview", form=form, countries=form.country_rows(), left_out=form.parsed.problems,
                          carried=self.carried_fields(form))
        try:
            saved = form.save_upload(request.user)
        except OverlapError as error:
            self.message_user(request, str(error), messages.ERROR)
            return render("upload", form=form)
        self.message_user(request, f"Saved the analytics figures for {saved}. The statistics are updated.",
                          messages.SUCCESS)
        return redirect("admin:platform_stats_analyticsupload_changelist")

    def carried_fields(self, form):
        """The checked answers as hidden fields for the preview: the countries
        as 'CODE,visitors' lines, so a file doesn't have to be sent again."""
        data = form.cleaned_data
        return [
            ("period_start", data["period_start"].isoformat()), ("period_end", data["period_end"].isoformat()),
            ("page_views", "" if data.get("page_views") is None else data["page_views"]),
            ("visitors", "" if data.get("visitors") is None else data["visitors"]),
            ("source", data.get("source") or ""), ("note", data.get("note") or ""),
            ("countries_text", form.parsed.canonical_text()),
        ]

from django.contrib import admin
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from .models import ListingFlag


@admin.register(ListingFlag)
class ListingFlagAdmin(admin.ModelAdmin):
    list_display = ["listing_name", "kind", "reason", "status", "user", "created_at"]
    list_filter = ["status", "reason", "created_at"]
    search_fields = ["tool__name", "resource__title", "comment", "user__email"]
    list_select_related = ["tool", "resource", "user"]
    date_hierarchy = "created_at"
    fields = ["listing_link", "reason", "comment", "user", "status", "created_at", "resolved_at", "resolved_by"]
    readonly_fields = ["listing_link", "reason", "comment", "user", "created_at", "resolved_at", "resolved_by"]
    actions = ["mark_resolved"]

    def has_add_permission(self, request):
        return False  # flags come only from the site

    @admin.display(description="Listing", ordering="created_at")
    def listing_name(self, obj):
        return obj.tool.name if obj.tool_id else obj.resource.title

    @admin.display(description="Type")
    def kind(self, obj):
        return obj.kind.capitalize()

    @admin.display(description="Listing")
    def listing_link(self, obj):
        if obj.tool_id:
            url = reverse("admin:tools_tool_change", args=[obj.tool_id])
        else:
            url = reverse("admin:resources_resourceitem_change", args=[obj.resource_id])
        return format_html('<a href="{}">{}</a>', url, self.listing_name(obj))

    def save_model(self, request, obj, form, change):
        if "status" in form.changed_data:
            resolved = obj.status == ListingFlag.Status.RESOLVED
            obj.resolved_at = timezone.now() if resolved else None
            obj.resolved_by = request.user if resolved else None
        super().save_model(request, obj, form, change)

    @admin.action(description="Mark resolved")
    def mark_resolved(self, request, queryset):
        updated = queryset.filter(status=ListingFlag.Status.OPEN).update(
            status=ListingFlag.Status.RESOLVED, resolved_at=timezone.now(), resolved_by=request.user,
        )
        self.message_user(request, f"{updated} flag{'s' if updated != 1 else ''} marked resolved.")

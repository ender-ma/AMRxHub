from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import LinkCheck, LinkCheckRun


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(LinkCheckRun)
class LinkCheckRunAdmin(ReadOnlyAdmin):
    list_display = [
        "started_at", "status", "trigger", "works_count", "broken_count", "unsure_count", "moved_count",
        "not_checked_count", "finished_at", "digest_sent",
    ]
    list_filter = ["status", "trigger"]
    ordering = ["-started_at"]


@admin.register(LinkCheck)
class LinkCheckAdmin(ReadOnlyAdmin):
    list_display = ["record_link", "result", "status_code", "reason", "url", "method", "attempts", "response_ms",
                    "checked_at"]
    list_filter = ["result", "run"]
    search_fields = ["url"]
    list_select_related = ["tool", "resource"]

    def has_delete_permission(self, request, obj=None):
        # Deleting a tool or resource also deletes its checks, and the admin asks
        # here first. Without this, curators who may delete records would be refused.
        if obj is not None:
            return request.user.has_perm("tools.delete_tool" if obj.tool_id else "resources.delete_resourceitem")
        return super().has_delete_permission(request)

    @admin.display(description="Record")
    def record_link(self, obj):
        page = "admin:tools_tool_change" if obj.tool_id else "admin:resources_resourceitem_change"
        name = obj.tool.name if obj.tool_id else obj.resource.title
        return format_html('<a href="{}">{}</a>', reverse(page, args=[obj.tool_id or obj.resource_id]), name)

from django.contrib import admin

from .models import ConsentRecord


@admin.register(ConsentRecord)
class ConsentRecordAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "analytics", "policy_version", "consent_id")
    list_filter = ("action", "analytics", "policy_version")
    search_fields = ("consent_id",)
    date_hierarchy = "created_at"

    # Records are evidence, so they can't be added or edited by hand
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

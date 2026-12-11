from django.contrib import admin
from django.db.models import OuterRef, Subquery

from .models import LinkCheck


class LinkStatusFilter(admin.SimpleListFilter):
    """For the tool and resource admin lists. The digest email links to these."""

    title = "Link status"
    parameter_name = "link_status"

    def lookups(self, request, model_admin):
        return [
            ("failing", "Failing (1 or more strikes)"),
            ("auto_flagged", "Auto-flagged"),
            ("unsure", "Unsure on last check"),
            ("moved", "Moved on last check"),
        ]

    def queryset(self, request, queryset):
        value = self.value()
        if value == "failing":
            return queryset.filter(link_fail_count__gte=1)
        if value == "auto_flagged":
            return queryset.filter(link_auto_flagged=True)
        if value in {"unsure", "moved"}:
            foreign_key = "tool" if queryset.model._meta.model_name == "tool" else "resource"
            last = LinkCheck.objects.filter(**{foreign_key: OuterRef("pk")}).order_by("-checked_at", "-pk")
            return queryset.annotate(last_link_result=Subquery(last.values("result")[:1])).filter(
                last_link_result=value)
        return queryset

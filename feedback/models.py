from django.conf import settings
from django.db import models
from django.db.models import Q


class ListingFlag(models.Model):
    """A signed-in user's report that a public tool or resource needs attention.

    Each flag is also emailed to TOOL_FLAG_EMAIL, as before. Saving it lets
    staff filter and resolve flags in the admin, and allows one open flag per
    user per listing.
    """

    class Reason(models.TextChoices):
        BROKEN_LINK = "broken_link", "Broken link"
        WRONG_INFO = "wrong_info", "Wrong or outdated information"
        DUPLICATE = "duplicate", "Duplicate listing"
        NOT_AMR = "not_amr", "Not related to AMR"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        RESOLVED = "resolved", "Resolved"

    tool = models.ForeignKey("tools.Tool", null=True, blank=True, on_delete=models.CASCADE, related_name="flags")
    resource = models.ForeignKey(
        "resources.ResourceItem", null=True, blank=True, on_delete=models.CASCADE, related_name="flags",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="listing_flags",
        help_text="Empty once the account is deleted.",
    )
    reason = models.CharField(max_length=20, choices=Reason.choices)
    comment = models.TextField(max_length=1000, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )

    class Meta:
        verbose_name = "Flag"
        verbose_name_plural = "Flags"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                name="flag_exactly_one_listing",
                condition=(Q(tool__isnull=False, resource__isnull=True) | Q(tool__isnull=True, resource__isnull=False)),
            ),
            models.UniqueConstraint(
                fields=["tool", "user"], name="flag_one_open_per_user_tool",
                condition=Q(status="open", tool__isnull=False, user__isnull=False),
            ),
            models.UniqueConstraint(
                fields=["resource", "user"], name="flag_one_open_per_user_resource",
                condition=Q(status="open", resource__isnull=False, user__isnull=False),
            ),
        ]

    def __str__(self):
        return f"{self.get_reason_display()}: {self.listing}"

    @property
    def listing(self):
        return self.tool or self.resource

    @property
    def kind(self):
        return "tool" if self.tool_id else "resource"

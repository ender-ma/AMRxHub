"""Admin helpers for tools and resources that are under an open submission.

Their approval status is read-only in the admin, and bulk approve/reject skips
them, so every decision goes through the submission and the submitter is told.
"""
from django.contrib import messages
from django.urls import reverse
from django.utils.html import format_html

from .models import Submission

LOCKED_FIELDS = ("approval_status", "rejection_reason")
SKIPPED = "{} record(s) skipped: they are public suggestions under review. Decide them from their submission."


def open_submission(record):
    if record is None or record.pk is None:
        return None
    field = "tool" if record._meta.model_name == "tool" else "resource"
    return Submission.objects.filter(status__in=Submission.OPEN, **{field: record}).first()


def without_open_submissions(request, queryset, admin):
    """The queryset minus records under an open submission, with a message if any were skipped."""
    field = "submission__status__in"
    locked = queryset.filter(**{field: Submission.OPEN})
    count = locked.count()
    if count:
        admin.message_user(request, SKIPPED.format(count), messages.WARNING)
    return queryset.exclude(pk__in=locked.values("pk"))


class SubmissionLockMixin:
    """For ToolAdmin and ResourceItemAdmin."""

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if open_submission(obj):
            fields += [name for name in LOCKED_FIELDS if name not in fields] + ["submission_notice"]
        return fields

    def get_fieldsets(self, request, obj=None):
        fieldsets = list(super().get_fieldsets(request, obj))
        if open_submission(obj):
            fieldsets.insert(0, ("Public suggestion", {"fields": ["submission_notice"]}))
        return fieldsets

    def submission_notice(self, obj):
        submission = open_submission(obj)
        if submission is None:
            return "-"
        url = reverse("admin:feedback_submission_change", args=[submission.pk])
        return format_html(
            'This record is a public suggestion ({}). Its approval status is set by the decision, so the '
            'submitter is always told. <a class="button" href="{}">Decide this submission</a>',
            submission.get_status_display(), url,
        )
    submission_notice.short_description = "Submission"

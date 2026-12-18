from django.contrib import admin, messages
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html

from linkcheck.checker import Config, check_url, make_session, normalise, why_not_checkable

from . import submissions as workflow
from .models import ListingFlag, Submission
from .workdays import working_days_between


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


# --- Public submissions (roadmap 3.1) ----------------------------------------

START_TARGET, DECIDE_TARGET = 2, 10  # working days (Review Procedure, 3.2)
OWN_SUBMISSION = "You submitted this yourself, so please pass it to another editor to review."


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    change_form_template = "admin/feedback/submission/change_form.html"
    list_display = ["name_display", "kind", "submitter_name", "status", "reviewer", "age", "submitted_at"]
    list_filter = ["kind", "status", ("reviewer", admin.RelatedOnlyFieldListFilter)]
    search_fields = ["tool__name", "resource__title", "submitter__first_name", "submitter__last_name",
                     "credit_name"]
    list_select_related = ["tool", "resource", "submitter", "reviewer"]
    ordering = ["-submitted_at"]
    fields = ["record_link", "kind", "status", "submitter_name", "reviewer", "relationship", "reviewer_notes",
              "credit_wanted", "credit_name", "decision_code", "decision_message", "decision_email_sent",
              "missing_details", "submitted_at", "review_started_at", "info_requested_at", "decided_at"]
    readonly_fields = fields

    def has_add_permission(self, request):
        return False  # submissions come only from the public form

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    @admin.display(description="Name")
    def name_display(self, obj):
        return obj.name

    @admin.display(description="Submitted by")
    def submitter_name(self, obj):
        return workflow.display_name(obj.submitter)

    @admin.display(description="Age (working days)")
    def age(self, obj):
        days = working_days_between(obj.submitted_at)
        if obj.status == Submission.Status.SUBMITTED and days > START_TARGET:
            return format_html('<strong style="color:#b45309" title="Not started after {} working days">{} ⚠</strong>',
                               START_TARGET, days)
        if obj.is_open and days > DECIDE_TARGET:
            return format_html('<strong style="color:#b91c1c" title="Not decided after {} working days">{} ⚠</strong>',
                               DECIDE_TARGET, days)
        return days

    @admin.display(description="Record")
    def record_link(self, obj):
        if obj.record is None:
            return "Deleted (spam)"
        return format_html('<a href="{}">{} ({})</a>', workflow.record_admin_path(obj), obj.name,
                           obj.record.get_approval_status_display())

    def get_urls(self):
        own = [
            path("<int:pk>/start-review/", self.admin_site.admin_view(self.start_review_view),
                 name="feedback_submission_start_review"),
            path("<int:pk>/check-link/", self.admin_site.admin_view(self.check_link_view),
                 name="feedback_submission_check_link"),
        ]
        return own + super().get_urls()

    def change_view(self, request, object_id, form_url="", extra_context=None):
        submission = self.get_object(request, object_id)
        extra_context = extra_context or {}
        if submission is not None:
            revisions = list(submission.revisions.select_related("saved_by"))
            extra_context.update({
                "submission": submission,
                "revisions": [(rev, workflow.changed_fields(rev)) for rev in revisions],
                "own_submission": submission.submitter_id == request.user.pk,
                "can_start": submission.status == Submission.Status.SUBMITTED,
                "link": (submission.tool.url if submission.tool_id else
                         submission.resource.link if submission.resource_id else ""),
            })
        return super().change_view(request, object_id, form_url, extra_context)

    def start_review_view(self, request, pk):
        submission = get_object_or_404(Submission, pk=pk)
        back = redirect("admin:feedback_submission_change", pk)
        if request.method != "POST":
            return back
        if not workflow.can_review(request.user, submission):
            self.message_user(request, OWN_SUBMISSION, messages.ERROR)
        elif workflow.start_review(request.user, submission):
            self.message_user(request, "Review started. You are the reviewer.", messages.SUCCESS)
        else:
            submission.refresh_from_db()
            self.message_user(request, f"This submission is now '{submission.get_status_display()}', so the review "
                                       "could not be started. Nothing was changed.", messages.WARNING)
        return back

    def check_link_view(self, request, pk):
        """The link checker's single-URL check. Shows the result; saves nothing."""
        submission = get_object_or_404(Submission, pk=pk)
        back = redirect("admin:feedback_submission_change", pk)
        if request.method != "POST" or submission.record is None:
            return back
        url = normalise(submission.tool.url if submission.tool_id else submission.resource.link)
        problem = why_not_checkable(url)
        if problem:
            self.message_user(request, f"Link not checked: {problem}.", messages.WARNING)
            return back
        config = Config.from_settings()
        outcome = check_url(make_session(config), url, config)
        level = {"works": messages.SUCCESS, "broken": messages.ERROR}.get(outcome.result, messages.WARNING)
        status = f", HTTP {outcome.status_code}" if outcome.status_code else ""
        self.message_user(request, f"Link check: {outcome.result} ({outcome.reason}{status}). Not saved.", level)
        return back

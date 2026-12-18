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


class Submission(models.Model):
    """The review workflow for a public suggestion (roadmap 3.1).

    The suggestion itself is a real Tool or ResourceItem, created as Pending
    Review, so reviewers complete it in the usual admin. This holds who sent it,
    where it is in review and how it was decided. Its status is separate from
    the record's approval status. Every status change is a conditional update
    (see feedback/submissions.py), so a submitter's edit and a reviewer's action
    can't overwrite each other.
    """

    class Kind(models.TextChoices):
        TOOL = "tool", "Tool"
        RESOURCE = "resource", "Resource"

    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Waiting for a reviewer"
        IN_REVIEW = "in_review", "In review"
        INFO_REQUESTED = "info_requested", "More information requested"
        ACCEPTED = "accepted", "Accepted"
        ACCEPTED_AS_RESOURCE = "accepted_as_resource", "Accepted as a resource"
        REJECTED = "rejected", "Not accepted"
        WITHDRAWN = "withdrawn", "Withdrawn"
        CLOSED = "closed", "Closed"
        SPAM = "spam", "Spam"

    OPEN = (Status.SUBMITTED, Status.IN_REVIEW, Status.INFO_REQUESTED)
    EDITABLE = (Status.SUBMITTED, Status.INFO_REQUESTED)

    class Relationship(models.TextChoices):
        DEVELOPER = "developer", "I develop or maintain it"
        USER = "user", "I use it"
        OTHER = "other", "Other"

    class Decision(models.TextChoices):
        A1 = "A1", "A1. Accepted"
        A2 = "A2", "A2. Accepted as a resource"
        R1 = "R1", "R1. Duplicate"
        R2 = "R2", "R2. Not related to AMR"
        R3 = "R3", "R3. Link not working"
        R4 = "R4", "R4. Tool needs coding"
        R5 = "R5", "R5. Tool not interactive"
        R6 = "R6", "R6. Tool outside scope"
        R7 = "R7", "R7. Resource outside scope"
        R8 = "R8", "R8. More information needed"
        SPAM = "spam", "Spam"
        WITHDRAWN = "withdrawn", "Withdrawn by the submitter"
        CLOSED = "closed", "Closed: no reply within 14 days"

    # The record under review. PROTECT: a record with a submission is decided
    # through the submission, never deleted from under it (the spam decision
    # unlinks the record first).
    tool = models.OneToOneField(
        "tools.Tool", null=True, blank=True, on_delete=models.PROTECT, related_name="submission",
    )
    resource = models.OneToOneField(
        "resources.ResourceItem", null=True, blank=True, on_delete=models.PROTECT, related_name="submission",
    )
    submitter = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="submissions",
        help_text="Empty once the account is deleted.",
    )
    kind = models.CharField(max_length=10, choices=Kind.choices)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.SUBMITTED, db_index=True)
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviewed_submissions",
        limit_choices_to={"is_staff": True},
    )

    relationship = models.CharField(max_length=10, choices=Relationship.choices)
    reviewer_notes = models.TextField("Notes for reviewers", max_length=2000, blank=True)
    credit_wanted = models.BooleanField(default=False)
    credit_name = models.CharField(max_length=100, blank=True)

    decision_code = models.CharField(max_length=10, choices=Decision.choices, blank=True)
    decision_message = models.TextField(blank=True, help_text="The decision email as sent.")
    decision_email_sent = models.BooleanField(null=True, help_text="Empty when no email is due.")
    missing_details = models.TextField(blank=True, help_text="What the reviewer asked for (R8).")

    submitted_at = models.DateTimeField(auto_now_add=True, db_index=True)
    review_started_at = models.DateTimeField(null=True, blank=True)
    info_requested_at = models.DateTimeField(null=True, blank=True)
    reminder_sent_at = models.DateTimeField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-submitted_at"]
        constraints = [
            # Exactly one record, except a spam submission, whose record is deleted
            models.CheckConstraint(
                name="submission_one_record",
                condition=(
                    Q(tool__isnull=False, resource__isnull=True)
                    | Q(tool__isnull=True, resource__isnull=False)
                    | Q(tool__isnull=True, resource__isnull=True, status="spam")
                ),
            ),
        ]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.name}"

    @property
    def record(self):
        return self.tool or self.resource

    @property
    def name(self):
        if self.tool_id:
            return self.tool.name
        if self.resource_id:
            return self.resource.title
        latest = self.revisions.first()  # a spam submission's record is deleted
        return (latest.data.get("name") or latest.data.get("title") or "") if latest else "(deleted)"

    @property
    def is_open(self):
        return self.status in self.OPEN

    @property
    def is_editable(self):
        return self.status in self.EDITABLE


class SubmissionRevision(models.Model):
    """What the submitter sent: one snapshot on submission and one per edit."""

    submission = models.ForeignKey(Submission, on_delete=models.CASCADE, related_name="revisions")
    number = models.PositiveIntegerField()
    data = models.JSONField()
    saved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    saved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["submission", "number"], name="revision_number_unique"),
        ]

    def __str__(self):
        return f"Revision {self.number} of {self.submission}"


class SubmissionUpload(models.Model):
    """A file a submitter uploaded with a suggestion: a tool's logo or
    screenshot, or a resource's image or PDF.

    The file is stored as soon as it passes the checks, so it survives the form
    being shown again and the preview step; it is attached to the tool when the
    suggestion is saved. These rows are what the storage limits count, and the
    daily job deletes files that were never attached.
    """

    class Kind(models.TextChoices):
        LOGO = "logo", "Logo"
        SCREENSHOT = "screenshot", "Screenshot"
        IMAGE = "image", "Resource image"
        PDF = "pdf_file", "Resource PDF"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                             related_name="submission_uploads")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    name = models.CharField(max_length=255, help_text="The file's name in media storage.")
    size = models.PositiveIntegerField(help_text="Bytes stored.")
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    submission = models.ForeignKey(Submission, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="uploads")
    created_at = models.DateTimeField(auto_now_add=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "created_at"]), models.Index(fields=["deleted_at"])]

    def __str__(self):
        return f"{self.get_kind_display()} {self.name}"

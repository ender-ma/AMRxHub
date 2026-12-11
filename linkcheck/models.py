from django.db import models
from django.db.models import Q


class LinkCheckRun(models.Model):
    """One run of `manage.py check_links`. Counts are of records, so a URL
    shared by two tools counts twice."""

    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        COMPLETED = "completed", "Completed"
        ABORTED = "aborted", "Aborted"
        FAILED = "failed", "Failed"

    class Trigger(models.TextChoices):
        SCHEDULE = "schedule", "Schedule"
        MANUAL = "manual", "Manual"

    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RUNNING)
    trigger = models.CharField(max_length=10, choices=Trigger.choices, default=Trigger.MANUAL)
    works_count = models.PositiveIntegerField("works", default=0)
    broken_count = models.PositiveIntegerField("broken", default=0)
    unsure_count = models.PositiveIntegerField("unsure", default=0)
    moved_count = models.PositiveIntegerField("moved", default=0)
    not_checked_count = models.PositiveIntegerField("not checked", default=0)
    abort_reason = models.TextField(blank=True)
    digest_sent = models.BooleanField(default=False)

    class Meta:
        verbose_name = "link check run"
        ordering = ["-started_at"]
        constraints = [
            # Two runs started at the same moment can't both pass the overlap check
            models.UniqueConstraint(
                fields=["status"], condition=Q(status="running"), name="linkcheck_one_running_run",
            ),
        ]

    def __str__(self):
        return f"{self.started_at:%Y-%m-%d %H:%M} UTC ({self.get_status_display()})"


class LinkCheck(models.Model):
    """The result of checking one record's link in one run."""

    class Result(models.TextChoices):
        WORKS = "works", "Works"
        BROKEN = "broken", "Broken"
        UNSURE = "unsure", "Unsure"
        MOVED = "moved", "Moved"
        NOT_CHECKED = "not_checked", "Not checked"

    run = models.ForeignKey(LinkCheckRun, on_delete=models.CASCADE, related_name="checks")
    tool = models.ForeignKey(
        "tools.Tool", on_delete=models.CASCADE, null=True, blank=True, related_name="link_checks",
    )
    resource = models.ForeignKey(
        "resources.ResourceItem", on_delete=models.CASCADE, null=True, blank=True, related_name="link_checks",
    )
    # Text, not URLField: holds whatever the record had, valid or not
    url = models.TextField("URL", blank=True)
    checked_at = models.DateTimeField(db_index=True)
    status_code = models.PositiveSmallIntegerField("HTTP status", null=True, blank=True)
    response_ms = models.PositiveIntegerField("response time (ms)", null=True, blank=True)
    method = models.CharField(max_length=4, blank=True, choices=[("HEAD", "HEAD"), ("GET", "GET")])
    attempts = models.PositiveSmallIntegerField(default=0, help_text="2 if the link failed and was tried again.")
    result = models.CharField(max_length=11, choices=Result.choices, db_index=True)
    reason = models.CharField(max_length=300, blank=True)
    final_url = models.TextField("final URL", blank=True, help_text="Where redirects led, if anywhere else.")
    is_strike = models.BooleanField(default=False, help_text="This check added a strike to the record.")

    class Meta:
        verbose_name = "link check"
        ordering = ["-checked_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(tool__isnull=False, resource__isnull=True) | Q(tool__isnull=True, resource__isnull=False),
                name="linkcheck_exactly_one_record",
            ),
        ]

    def __str__(self):
        return f"{self.url} ({self.get_result_display()})"

    @property
    def record(self):
        return self.tool or self.resource

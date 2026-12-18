"""Daily housekeeping for information requests (R8), run by
`manage.py process_submissions` (and `run_daily_jobs`).

- Day 10 without a resubmission: a reminder to the submitter (once).
- Day 14: the submission is closed, its record set to Rejected with the reason
  "Closed: no reply within 14 days", and the submitter is told politely.
- Uploaded images never attached to a suggestion are deleted after a day.

Days count from the information request. Each step is a conditional update, so
running the command twice, or alongside a resubmission, changes nothing extra.
"""
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from linkcheck.actions import system_user
from main.mail import send_email_now

from . import uploads
from .audit import log
from .decisions import CLOSED_REASON, absolute, greeting, reject
from .models import Submission

REMIND_AFTER = timedelta(days=10)
CLOSE_AFTER = timedelta(days=14)
SYSTEM_EMAIL = "submissions@amrxhub.invalid"  # .invalid can never receive email
S = Submission.Status


@dataclass
class Report:
    reminded: list = field(default_factory=list)
    closed: list = field(default_factory=list)
    failed_emails: list = field(default_factory=list)
    uploads_deleted: int = 0


def housekeeping_user():
    return system_user(SYSTEM_EMAIL, "Submissions", "housekeeping")


def reply_to():
    return [settings.SUBMISSIONS_INBOX_EMAIL] if settings.SUBMISSIONS_INBOX_EMAIL else []


def email(submission, subject, paragraphs, label):
    submitter = submission.submitter
    if not submitter or not submitter.email:
        return True
    body = "\n\n".join([greeting(submission), *paragraphs, "Best wishes,\nThe AMRx Hub curation team"]) + "\n"
    return send_email_now(subject, body, [submitter.email], label=label, reply_to=reply_to())


def remind(submission, now):
    claimed = Submission.objects.filter(
        pk=submission.pk, status=S.INFO_REQUESTED, info_requested_at=submission.info_requested_at,
        reminder_sent_at__isnull=True,
    ).update(reminder_sent_at=now)
    if not claimed:
        return None
    edit_url = absolute(reverse("feedback:submission_edit", args=[submission.pk]))
    return email(submission, f"Reminder: more information needed for {submission.name}", [
        f"A few days ago we asked for a little more information to review {submission.name}: "
        f"{submission.missing_details.rstrip('.')}.",
        f"You can add it and send it back to us here: {edit_url}",
        "If we don't hear from you within 4 days, we'll close the suggestion. You're welcome to send it again later.",
    ], "submission reminder")


def close(submission, now, actor):
    with transaction.atomic():
        claimed = Submission.objects.filter(
            pk=submission.pk, status=S.INFO_REQUESTED, info_requested_at=submission.info_requested_at,
        ).update(status=S.CLOSED, decision_code=Submission.Decision.CLOSED, decided_at=now, updated_at=now,
                 decision_email_sent=None)
        if not claimed:
            return None
        record = submission.record
        if record is not None:
            reject(record, actor, CLOSED_REASON)
            log(actor, record, f"Rejected: {CLOSED_REASON} (submission {submission.pk}).")
        log(actor, submission, CLOSED_REASON)
    suggest_url = absolute(reverse("feedback:suggest_start"))
    sent = email(submission, f"Your suggestion has been closed: {submission.name}", [
        f"Thank you again for suggesting {submission.name}. We asked for a little more information 14 days ago "
        "and haven't heard back, so we've closed the suggestion for now.",
        f"If you'd still like us to consider it, you are welcome to send a new suggestion: {suggest_url}",
    ], "submission closed")
    Submission.objects.filter(pk=submission.pk).update(decision_email_sent=sent)
    return sent


def process(now=None):
    now = now or timezone.now()
    report = Report()
    waiting = Submission.objects.filter(status=S.INFO_REQUESTED, info_requested_at__isnull=False).select_related(
        "submitter", "tool", "resource")
    actor = None
    for submission in waiting.filter(info_requested_at__lte=now - CLOSE_AFTER):
        actor = actor or housekeeping_user()
        sent = close(submission, now, actor)
        if sent is not None:
            report.closed.append(submission)
            if not sent:
                report.failed_emails.append(submission)
    for submission in waiting.filter(info_requested_at__lte=now - REMIND_AFTER, info_requested_at__gt=now - CLOSE_AFTER,
                                     reminder_sent_at__isnull=True):
        sent = remind(submission, now)
        if sent is not None:
            report.reminded.append(submission)
            if not sent:
                report.failed_emails.append(submission)
    report.uploads_deleted = uploads.clean_abandoned(now)
    return report

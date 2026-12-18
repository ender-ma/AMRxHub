"""The public-submission workflow (roadmap 3.1): creating, editing,
withdrawing and starting the review of a suggestion, and the emails.

Every status change is a conditional update that applies only if the status is
still what the action expects, so a submitter's edit and a reviewer's action
can never overwrite each other. Each function returns True if it applied.
"""
from django.conf import settings
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from main.mail import send_email_later
from resources.models import ResourceItem
from tools.models import Tool

from . import uploads
from .audit import ADDITION, log
from .models import Submission, SubmissionRevision

S = Submission.Status

WITHDRAWN_REASON = "Withdrawn by the submitter."


def absolute(path):
    return settings.SITE_BASE_URL + path


def display_name(user):
    """How staff emails name the submitter: never their email address."""
    if user is None:
        return "A deleted account"
    return f"{user.first_name} {user.last_name}".strip() or "A registered user"


def profile_display_name(user):
    return f"{user.first_name} {user.last_name}".strip()


def snapshot(record, submission):
    """The submitted fields as JSON, for revisions."""
    if isinstance(record, Tool):
        fields = ["name", "short_description", "description", "url", "tool_type", "institution", "version",
                  "author", "license", "features", "requirements"]
    else:
        fields = ["title", "description", "link", "link_text"]
    data = {name: getattr(record, name) for name in fields}
    # The stored file names, so a changed file shows as changed
    for name in ("logo", "screenshot") if isinstance(record, Tool) else ("image", "pdf_file"):
        data[name] = getattr(record, name).name or ""
    data["category"] = record.category.name
    data["category_id"] = record.category_id
    for name in ("relationship", "reviewer_notes", "credit_wanted", "credit_name"):
        data[name] = getattr(submission, name)
    return data


def add_revision(submission, record, user):
    number = (submission.revisions.order_by("-number").values_list("number", flat=True).first() or 0) + 1
    return SubmissionRevision.objects.create(
        submission=submission, number=number, data=snapshot(record, submission), saved_by=user,
    )


def changed_fields(revision):
    """Names of fields that differ from the previous revision."""
    previous = (SubmissionRevision.objects.filter(submission=revision.submission_id, number__lt=revision.number)
                .order_by("-number").first())
    if previous is None:
        return set()
    keys = set(revision.data) | set(previous.data)
    return {key for key in keys if revision.data.get(key) != previous.data.get(key)} - {"category_id"}


# --- Creating and editing -------------------------------------------------

def create_submission(user, kind, form):
    """Save a suggestion: the record (Pending Review), its Submission, the
    first revision and the audit entries, in one transaction. The emails go
    after the transaction commits."""
    with transaction.atomic():
        record = form.save(commit=False)
        record.approval_status = "pending"  # both models default to approved
        record.is_active = True
        record.added_by = record.updated_by = user
        record.save()
        submission = Submission.objects.create(
            kind=kind, submitter=user, **{kind: record}, **form.workflow_data(),
        )
        if form.image_kinds:
            uploads.apply(record, form.image_choices(), submission)
            record.save(update_fields=list(form.image_kinds))
        add_revision(submission, record, user)
        log(user, record, f"Suggested through the public form (submission {submission.pk}).", ADDITION)
        log(user, submission, "Submitted.", ADDITION)
    email_submitter_received(submission)
    email_inbox_new(submission)
    return submission


def edit_submission(user, submission, form):
    """Save the submitter's edit, if the submission can still be edited."""
    record_fields = list(form._meta.fields)
    with transaction.atomic():
        # Locks the row until commit, so "Start review" waits for this edit
        allowed = Submission.objects.filter(
            pk=submission.pk, submitter=user, status__in=Submission.EDITABLE,
        ).update(updated_at=timezone.now(), **form.workflow_data())
        if not allowed:
            return False
        record = form.save(commit=False)
        record.updated_by = user
        record.person_changed(form.changed_data, form.url_field)  # a new link restarts its strikes
        replaced = uploads.apply(record, form.image_choices(), submission)
        record.save(update_fields=record_fields + list(form.image_kinds)
                    + ["updated_by", "updated_at", "link_fail_count"])
        submission.refresh_from_db()
        add_revision(submission, record, user)
        log(user, record, f"Edited by the submitter (submission {submission.pk}).")
        for name in replaced:  # delete replaced images only once the edit is saved
            transaction.on_commit(lambda name=name: uploads.discard_name(name))
    if submission.reviewer_id:
        email_reviewer(submission, "edited")
    return True


def withdraw(user, submission):
    with transaction.atomic():
        now = timezone.now()
        done = Submission.objects.filter(pk=submission.pk, submitter=user, status__in=Submission.OPEN).update(
            status=S.WITHDRAWN, decision_code=Submission.Decision.WITHDRAWN, decided_at=now, updated_at=now,
        )
        if not done:
            return False
        submission.refresh_from_db()
        record = submission.record
        type(record).objects.filter(pk=record.pk).update(
            approval_status="rejected", rejection_reason=WITHDRAWN_REASON, approved_by=None, approved_at=None,
        )
        log(user, submission, "Withdrawn by the submitter.")
    if submission.reviewer_id:
        email_reviewer(submission, "withdrawn")
    return True


def remove_credit(user, submission):
    """Allowed at any time, also after a decision: it also removes the
    "Suggested by" badge from the listing."""
    with transaction.atomic():
        done = Submission.objects.filter(pk=submission.pk, submitter=user).update(
            credit_wanted=False, credit_name="", updated_at=timezone.now(),
        )
        record = submission.record
        if done and record is not None:
            type(record).objects.filter(pk=record.pk, suggested_by_user=user).update(
                suggested_by_name="", suggested_by_user=None,
            )
    return bool(done)


def clear_credit_for(user):
    """On account deletion: remove the person's name from every listing and submission."""
    for model in (Tool, ResourceItem):
        model.objects.filter(suggested_by_user=user).update(suggested_by_name="", suggested_by_user=None)
    Submission.objects.filter(submitter=user).update(credit_wanted=False, credit_name="")


def send_back(user, submission):
    """After an information request, return it to the same reviewer."""
    done = Submission.objects.filter(
        pk=submission.pk, submitter=user, status=S.INFO_REQUESTED,
    ).update(status=S.IN_REVIEW, updated_at=timezone.now())
    if done:
        submission.refresh_from_db()
        log(user, submission, "Sent back to the reviewer by the submitter.")
        if submission.reviewer_id:
            email_reviewer(submission, "sent_back")
    return bool(done)


# --- Reviewing -------------------------------------------------------------

def can_review(user, submission):
    """Any active staff member or superuser, except the person who submitted it."""
    return user.is_active and (user.is_staff or user.is_superuser) and submission.submitter_id != user.pk


def start_review(user, submission):
    now = timezone.now()
    done = Submission.objects.filter(pk=submission.pk, status=S.SUBMITTED).exclude(submitter=user).update(
        status=S.IN_REVIEW, reviewer=user, review_started_at=now, updated_at=now,
    )
    if done:
        submission.refresh_from_db()
        log(user, submission, "Review started.")
    return bool(done)


# --- Emails ----------------------------------------------------------------

def links(submission):
    detail = reverse("feedback:submission_detail", args=[submission.pk])
    return {
        "detail_url": absolute(detail),
        "edit_url": absolute(reverse("feedback:submission_edit", args=[submission.pk])),
        "withdraw_url": absolute(detail) + "#withdraw",
        "admin_url": absolute(reverse("admin:feedback_submission_change", args=[submission.pk])),
        "record_admin_url": absolute(record_admin_path(submission)) if submission.record else "",
    }


def record_admin_path(submission):
    if submission.tool_id:
        return reverse("admin:tools_tool_change", args=[submission.tool_id])
    return reverse("admin:resources_resourceitem_change", args=[submission.resource_id])


def render_email(template, submission, **extra):
    context = {"submission": submission, "name": submission.name, "record": submission.record,
               "submitter_name": display_name(submission.submitter), **links(submission), **extra}
    text = render_to_string(f"feedback/emails/{template}.txt", context).strip() + "\n"
    subject, _, body = text.partition("\n")
    return subject.removeprefix("Subject:").strip(), body.lstrip("\n")


def email_submitter_received(submission):
    if not submission.submitter:
        return
    subject, body = render_email("received", submission)
    send_email_later(subject, body, [submission.submitter.email], label="submission received")


def triage(submission):
    """Who is copied in: organism-specific tools go to one curator,
    general-use tools and resources to another."""
    organism = submission.tool_id and submission.tool.category.category_type == "organism"
    return ("organism-specific tool", settings.SUBMISSIONS_CC_ORGANISM_TOOLS) if organism \
        else ("general-use tool" if submission.tool_id else "resource", settings.SUBMISSIONS_CC_OTHER)


def email_inbox_new(submission):
    group, cc = triage(submission)
    to = [settings.SUBMISSIONS_INBOX_EMAIL] if settings.SUBMISSIONS_INBOX_EMAIL else list(cc)
    cc = [address for address in cc if address not in to]
    if not to:
        return
    subject, body = render_email("inbox_new", submission, group=group)
    send_email_later(subject, body, to, cc=cc, label="submission inbox")


def email_reviewer(submission, event):
    reviewer = submission.reviewer
    if reviewer is None or not reviewer.email:
        return
    subject, body = render_email(f"reviewer_{event}", submission, reviewer=reviewer)
    send_email_later(subject, body, [reviewer.email], label=f"submission {event}")

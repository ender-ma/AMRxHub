"""Deciding a public submission (roadmap 3.3): the standard wording from the
Review Procedure for Public Submissions (3.2), applying each outcome, and the
decision emails.

Each decision is one transaction, conditional on the submission's status, with
an audit-trail entry naming the reviewer. The email is sent after the
transaction commits; if it fails, the decision stands, the email is marked as
not sent and staff can resend it.
"""
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from linkcheck.mixins import LinkCheckedModel
from main.mail import send_email_now
from resources.models import ResourceItem

from . import uploads
from .audit import log
from .models import Submission
from .suggest_forms import criteria_url

D = Submission.Decision
S = Submission.Status

REJECTIONS = (D.R1, D.R2, D.R3, D.R4, D.R5, D.R6, D.R7)
TOOL_ONLY = (D.A2, D.R4, D.R5, D.R6)
RESOURCE_ONLY = (D.R7,)
MOVED_REASON = "Moved to resources."
CLOSED_REASON = "Closed: no reply within 14 days."

# The standard wording (3.2). Placeholders: {name}, {page_link}, {url},
# {criteria_link}, {duplicate_link}, {missing_details}.
WORDING = {
    D.A1: "Thank you for your suggestion. {name} meets our inclusion criteria and has been added to AMRx Hub: "
          "{page_link}",
    D.A2: "Thank you for your suggestion. {name} is not an interactive analysis tool, so we have listed it in our "
          "Resources directory instead: {page_link}",
    D.R1: "This item is already listed in AMRx Hub: {duplicate_link}. If you have updated information about it, "
          "please reply and we will review it.",
    D.R2: "We could not accept {name} because it does not have a primary application or relevance to antimicrobial "
          "resistance, which is the scope of AMRx Hub. Our inclusion criteria are published here: {criteria_link}",
    D.R3: "We could not open the link or file you provided ({url}), so we could not verify the item. If you send a "
          "working link, we will gladly review it again.",
    D.R4: "We could not list {name} as a tool because it requires coding or programming knowledge to use. Our Tools "
          "directory is for web platforms that can be used without coding. If a web version becomes available, "
          "please let us know.",
    D.R5: "We could not list {name} as a tool because it does not run an analysis in which the user provides input "
          "and receives results.",
    D.R6: "We could not accept {name} because it does not target the organisms our Tools directory currently covers "
          "(the ESKAPE pathogens and Mycobacterium tuberculosis) and is not a general-use AMR analysis tool. Details "
          "are in our inclusion criteria: {criteria_link}",
    D.R7: "We could not accept {name} because it does not match a focus area of our Resources directory: AMR "
          "knowledge and publications, surveillance and AMR data, One Health and sector resources, guidelines and "
          "stewardship, laboratory protocols and training, or environmental AMR and pollution.",
    D.R8: "We need a little more information to review {name}: {missing_details}. Please reply within 14 days and "
          "we will continue the review.",
}
NEW_SUGGESTION = "If the situation changes, you are welcome to send us a new suggestion: {suggest_link}"

SUBJECTS = {
    D.A1: "Your suggestion is now on AMRx Hub: {name}",
    D.A2: "Your suggestion is now in our Resources directory: {name}",
    D.R8: "More information needed: {name}",
}
REJECTED_SUBJECT = "Your suggestion to AMRx Hub: {name}"
A2_PLACEHOLDER = "[the new resource page: added when you confirm]"


def absolute(path):
    return settings.SITE_BASE_URL + path


def outcomes_for(submission):
    """The outcomes a reviewer may choose for this submission."""
    is_tool = submission.tool_id is not None
    allowed = []
    for code, label in D.choices:
        if code in (D.WITHDRAWN, D.CLOSED):
            continue
        if (code in TOOL_ONLY and not is_tool) or (code in RESOURCE_ONLY and is_tool):
            continue
        allowed.append((code, label))
    return allowed


def public_path(record):
    if record._meta.model_name == "tool":
        return reverse("tools:tool_detail", args=[record.pk])
    return reverse("resources:resource_detail", args=[record.pk])


def greeting(submission):
    first = submission.submitter.first_name.strip() if submission.submitter else ""
    return f"Dear {first}," if first else "Hello,"


def standard_text(code, submission, duplicate_link="", missing_details="", page_link=""):
    """The filled-in standard sentence for an outcome."""
    record = submission.record
    url = (record.url if submission.tool_id else record.link) if record else ""
    return WORDING[code].format(
        name=submission.name, page_link=page_link, url=url, criteria_link=absolute(criteria_url()),
        duplicate_link=duplicate_link, missing_details=(missing_details or "").strip().rstrip("."),
    )


def draft_email(code, submission, duplicate_link="", missing_details=""):
    """(subject, body) prefilled from the standard wording, for the reviewer to edit."""
    if code == D.SPAM:
        return "", ""
    page_link = ""
    if code == D.A1:
        page_link = absolute(public_path(submission.record))
    elif code == D.A2:
        page_link = A2_PLACEHOLDER
    parts = [greeting(submission), standard_text(code, submission, duplicate_link, missing_details, page_link)]
    if code in REJECTIONS:
        parts.append(NEW_SUGGESTION.format(suggest_link=absolute(reverse("feedback:suggest_start"))))
    parts.append("Best wishes,\nThe AMRx Hub curation team")
    subject = SUBJECTS.get(code, REJECTED_SUBJECT).format(name=submission.name)
    return subject, "\n\n".join(parts) + "\n"



@dataclass
class Result:
    ok: bool
    message: str
    email_sent: bool | None = None


def set_credit(record, submission):
    if submission.credit_wanted and submission.credit_name.strip() and submission.submitter_id:
        record.suggested_by_name = submission.credit_name.strip()[:100]
        record.suggested_by_user_id = submission.submitter_id
    else:
        record.suggested_by_name, record.suggested_by_user_id = "", None


def approve(record, reviewer, now):
    record.approval_status = "approved"
    record.is_active = True
    record.rejection_reason = ""
    record.approved_by, record.approved_at = reviewer, now
    record.updated_by = reviewer
    for name, value in LinkCheckedModel.PERSON_DECIDED.items():
        setattr(record, name, value)


def reject(record, reviewer, reason):
    type(record).objects.filter(pk=record.pk).update(
        approval_status="rejected", rejection_reason=reason, approved_by=None, approved_at=None,
        updated_by=reviewer, updated_at=timezone.now(), **LinkCheckedModel.PERSON_DECIDED,
    )


def decide(submission, reviewer, code, expected_status, subject="", body="", resource_category=None,
           missing_details=""):
    """Apply a decision. Returns a Result; nothing changes unless the
    submission is still in `expected_status`."""
    if submission.submitter_id == reviewer.pk:
        return Result(False, "You submitted this yourself, so please pass it to another editor.")
    if code not in dict(outcomes_for(submission)):
        return Result(False, "That outcome isn't available for this submission.")
    now = timezone.now()
    with transaction.atomic():
        changes = {"decision_code": code, "updated_at": now, "reviewer": submission.reviewer or reviewer}
        if code == D.R8:
            changes.update(status=S.INFO_REQUESTED, info_requested_at=now, reminder_sent_at=None,
                           missing_details=missing_details.strip(), decision_message=body)
        elif code == D.SPAM:
            changes.update(status=S.SPAM, decided_at=now, decision_message="", decision_email_sent=None,
                           tool=None, resource=None)
        else:
            status = {D.A1: S.ACCEPTED, D.A2: S.ACCEPTED_AS_RESOURCE}.get(code, S.REJECTED)
            changes.update(status=status, decided_at=now, decision_message=body)
        record = submission.record
        claimed = (Submission.objects.filter(pk=submission.pk, status=expected_status)
                   .exclude(submitter=reviewer).update(**changes))
        if not claimed:
            current = Submission.objects.get(pk=submission.pk).get_status_display()
            return Result(False, f"This submission changed in the meantime (it is now '{current}'). "
                                 "Nothing was changed. Please look at it again.")

        if code == D.A1:
            approve(record, reviewer, now)
            set_credit(record, submission)
            record.save()
            log(reviewer, record, f"Approved: public suggestion accepted (A1, submission {submission.pk}).")
        elif code == D.A2:
            tool = record
            resource = ResourceItem(
                category=resource_category, title=tool.name, description=tool.description, link=tool.url,
                link_text=f"Visit {tool.name}"[:100], added_by=submission.submitter,
            )
            approve(resource, reviewer, now)
            set_credit(resource, submission)
            resource.save()
            reject(tool, reviewer, MOVED_REASON)
            Submission.objects.filter(pk=submission.pk).update(tool=None, resource=resource)
            body = body.replace(A2_PLACEHOLDER, absolute(public_path(resource)))
            Submission.objects.filter(pk=submission.pk).update(decision_message=body)
            log(reviewer, tool, f"Rejected: moved to resources (A2, submission {submission.pk}).")
            log(reviewer, resource, f"Created from tool suggestion {tool.pk} (A2, submission {submission.pk}).")
        elif code in REJECTIONS:
            reason = f"{D(code).label}. {standard_text(code, submission)}"
            reject(record, reviewer, reason)
            log(reviewer, record, f"Rejected: {D(code).label} (submission {submission.pk}).")
        elif code == D.SPAM:
            uploads.discard_for(submission)  # the submitter's images go with the record
            record.delete()
        submission.refresh_from_db()
        log(reviewer, submission, f"Decided: {D(code).label}.")

    if code == D.SPAM:
        return Result(True, "Marked as spam. The record was deleted and no email was sent.")
    sent = send_decision_email(submission, subject, submission.decision_message)
    message = f"Decision saved: {D(code).label}."
    return Result(True, message + ("" if sent else " The email could not be sent; use Resend."), sent)


def send_decision_email(submission, subject=None, body=None):
    """Send (or resend) the decision email and record whether it went."""
    submitter = submission.submitter
    body = body if body is not None else submission.decision_message
    subject = subject or (SUBJECTS.get(submission.decision_code, REJECTED_SUBJECT).format(name=submission.name))
    sent = bool(submitter and submitter.email) and send_email_now(
        subject, body, [submitter.email], label="submission decision",
        reply_to=[settings.SUBMISSIONS_INBOX_EMAIL] if settings.SUBMISSIONS_INBOX_EMAIL else [],
    )
    Submission.objects.filter(pk=submission.pk).update(decision_email_sent=sent)
    submission.decision_email_sent = sent
    return sent


def resend(submission):
    if submission.decision_email_sent is not False:
        return False
    return send_decision_email(submission)

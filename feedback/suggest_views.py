"""Pages for "Suggest a tool or resource" and the submitter's own submissions."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from authentication.utils import email_verified_required
from main import ratelimit
from tools.models import Tool

from . import submissions as workflow
from . import uploads
from .antispam import spam_problem, started_token
from .models import Submission
from .suggest_forms import FORMS, WORKFLOW_FIELDS, criteria_url

DAILY_LIMIT = (5, 60 * 60 * 24)  # new submissions per user, and per IP address
KINDS = ("tool", "resource")
SESSION_KEY = "suggest:{}"
STATUS_NOTES = {
    Submission.Status.SUBMITTED: "Waiting for a reviewer. You can edit it until a reviewer starts.",
    Submission.Status.IN_REVIEW: "A reviewer is looking at this. Reply to our email if you need to change something.",
    Submission.Status.INFO_REQUESTED: "We need more information. Edit your suggestion, then send it back to the "
                                      "reviewer.",
    Submission.Status.ACCEPTED: "Accepted and listed on AMRx Hub. Thank you.",
    Submission.Status.ACCEPTED_AS_RESOURCE: "Accepted and listed in our Resources directory. Thank you.",
    Submission.Status.REJECTED: "We couldn't accept this suggestion. Our email explains why.",
    Submission.Status.WITHDRAWN: "You withdrew this suggestion.",
    Submission.Status.CLOSED: "Closed because we didn't hear back within 14 days.",
    Submission.Status.SPAM: "Closed.",
}
LOOKS_AUTOMATED = "Please take a moment to check the form, then send it again."
NOT_EDITABLE = "A reviewer has started looking at this, so it can't be edited now. Reply to our email if you " \
               "need to change something."

verified = email_verified_required(message="Please verify your email address before suggesting a tool or resource.",
                                   keep_next=True)


def check_kind(kind):
    if kind not in KINDS:
        raise Http404("No such kind.")


def start(request):
    return render(request, "feedback/suggest/start.html", {"criteria_url": criteria_url()})


def form_context(form, kind, **extra):
    return {"form": form, "kind": kind, "criteria_url": criteria_url(), "workflow_fields": WORKFLOW_FIELDS,
            "record_fields": [form[name] for name in form._meta.fields], **extra}


def plain(data):
    """Posted data as a plain dict that the session can store (files are
    stored separately and referred to by token: see feedback/uploads.py)."""
    data = {key: data.get(key) for key in data}
    data.pop("csrfmiddlewaretoken", None)
    return data


def with_fresh_token(data):
    """Bound data to show again, with a new start time and an empty honeypot."""
    return {**plain(data), "started": started_token(), "website": ""}


@verified
def suggest_form(request, kind):
    check_kind(kind)
    form_class = FORMS[kind]
    if request.method == "POST":
        form = form_class(request.POST, request.FILES, user=request.user)
        problem = spam_problem(request.POST)
        valid = form.is_valid()
        data = plain(request.POST)
        if not problem:
            data.update(form.store_uploads())  # keep good images even if other answers need fixing
        if not problem and valid:
            request.session[SESSION_KEY.format(kind)] = data
            return redirect("feedback:suggest_preview", kind=kind)
        if problem:
            messages.error(request, LOOKS_AUTOMATED)
        shown = form_class(with_fresh_token(data), user=request.user)
        shown.is_valid()  # show the errors again with the new token
        for name, errors in form.errors.items():  # file errors aren't repeated without the file
            if name in shown.fields and name not in shown.errors:
                for error in errors:
                    shown.add_error(name, error)
        return render(request, "feedback/suggest/form.html", form_context(shown, kind), status=400)

    saved = request.session.get(SESSION_KEY.format(kind))
    if saved and request.GET.get("edit"):
        form = form_class({**saved, "started": started_token()}, user=request.user)
    else:
        form = form_class(user=request.user, initial={"started": started_token(),
                                                      "credit_name": workflow.profile_display_name(request.user)})
    return render(request, "feedback/suggest/form.html", form_context(form, kind))


def preview_rows(form):
    """(label, value) for every answer, as the person will see it."""
    rows = []
    for name in list(form._meta.fields) + ["relationship", "reviewer_notes", "credit_wanted", "credit_name"]:
        field, value = form.fields[name], form.cleaned_data.get(name)
        if name == "credit_name" and not form.cleaned_data.get("credit_wanted"):
            continue
        if hasattr(field, "choices") and not hasattr(field, "queryset"):
            value = dict(field.choices).get(value, value)
        if isinstance(value, bool):
            value = "Yes" if value else "No"
        rows.append((field.label, value or "—"))
    return rows


@verified
def suggest_preview(request, kind):
    check_kind(kind)
    saved = request.session.get(SESSION_KEY.format(kind))
    if not saved:
        return redirect("feedback:suggest_form", kind=kind)
    form = FORMS[kind](saved, user=request.user)
    if not form.is_valid() or spam_problem(saved):
        return redirect(reverse("feedback:suggest_form", args=[kind]) + "?edit=1")

    if request.method == "POST":
        if not (ratelimit.allow("suggest-user", request.user.pk, *DAILY_LIMIT)
                and ratelimit.allow_real_ip(request, "suggest-ip", *DAILY_LIMIT)):
            messages.error(request, "You've sent several suggestions today. Please try again tomorrow.")
            return redirect("feedback:suggest_preview", kind=kind)
        submission = workflow.create_submission(request.user, kind, form)
        del request.session[SESSION_KEY.format(kind)]
        return redirect("feedback:suggest_thanks", pk=submission.pk)

    return render(request, "feedback/suggest/preview.html", {
        "kind": kind, "rows": preview_rows(form), "duplicates": form.duplicates, "images": preview_images(form),
    })


def preview_images(form):
    """(label, url, is_pdf) for the files that will be sent."""
    return [(form.fields[kind].label, uploads.url(choice.name), uploads.RULES[kind].is_pdf)
            for kind, choice in form.image_choices().items() if choice]


@login_required
def suggest_thanks(request, pk):
    submission = get_object_or_404(Submission, pk=pk, submitter=request.user)
    return render(request, "feedback/suggest/thanks.html", {"submission": submission})


# --- The submitter's own submissions ----------------------------------------

def visible_submission(request, pk):
    """The submitter and staff may see a submission; everyone else gets a 404."""
    submission = get_object_or_404(Submission.objects.select_related("tool__category", "resource__category"), pk=pk)
    if submission.submitter_id != request.user.pk and not request.user.is_staff:
        raise Http404("No such submission.")
    return submission


def own_submission(request, pk):
    return get_object_or_404(Submission, pk=pk, submitter=request.user)


@login_required
def my_submissions(request):
    items = Submission.objects.filter(submitter=request.user).select_related("tool", "resource")
    return render(request, "feedback/submissions/list.html", {"submissions": items})


DETAIL_LABELS = {
    "name": "Name", "title": "Title", "short_description": "Short description", "description": "Description",
    "category": "Category", "url": "URL", "link": "Link", "link_text": "Link text", "tool_type": "Tool type",
    "institution": "Institution", "version": "Version", "author": "Authors", "license": "Licence",
    "features": "Features", "requirements": "Requirements", "relationship": "Your connection to it",
    "reviewer_notes": "Notes for reviewers", "credit_wanted": "Show 'Suggested by'", "credit_name": "Name to show",
}


def detail_rows(data):
    """(label, value) for the latest revision, in a readable order."""
    displays = {"relationship": dict(Submission.Relationship.choices), "tool_type": dict(Tool.TOOL_TYPES)}
    rows = []
    for key, label in DETAIL_LABELS.items():
        if key not in data:
            continue
        value = data[key]
        if key in displays:
            value = displays[key].get(value, value)
        if isinstance(value, bool):
            value = "Yes" if value else "No"
        rows.append((label, value))
    return rows


def record_images(record):
    """(label, url, is_pdf) for a record's uploaded files."""
    if record is None:
        return []
    kinds = ("logo", "screenshot") if isinstance(record, Tool) else ("image", "pdf_file")
    files = []
    for kind in kinds:
        file = getattr(record, kind)
        if file:
            rule = uploads.RULES[kind]
            files.append((rule.label[:1].upper() + rule.label[1:], file.url, rule.is_pdf))
    return files


@login_required
def submission_detail(request, pk):
    submission = visible_submission(request, pk)
    latest = submission.revisions.first()
    return render(request, "feedback/submissions/detail.html", {
        "submission": submission,
        "details": detail_rows(latest.data) if latest else [],
        "images": record_images(submission.record),
        "status_note": STATUS_NOTES.get(submission.status, ""),
        "is_submitter": submission.submitter_id == request.user.pk,
    })


@email_verified_required(message="Please verify your email address before editing your suggestion.", keep_next=True)
def submission_edit(request, pk):
    submission = own_submission(request, pk)
    if not submission.is_editable:
        messages.info(request, NOT_EDITABLE)
        return redirect("feedback:submission_detail", pk=pk)
    form_class = FORMS[submission.kind]
    record = submission.record
    if request.method == "POST":
        form = form_class(request.POST, request.FILES, instance=record, editing=record, user=request.user)
        problem = spam_problem(request.POST)
        valid = form.is_valid()
        data = plain(request.POST)
        if not problem:
            data.update(form.store_uploads())
        if not problem and valid:
            if workflow.edit_submission(request.user, submission, form):
                messages.success(request, "Your changes are saved.")
            else:
                messages.error(request, NOT_EDITABLE)
            return redirect("feedback:submission_detail", pk=pk)
        if problem:
            messages.error(request, LOOKS_AUTOMATED)
        shown = form_class(with_fresh_token(data), instance=submission.record, editing=submission.record,
                           user=request.user)
        shown.is_valid()
        for name, errors in form.errors.items():
            if name in shown.fields and name not in shown.errors:
                for error in errors:
                    shown.add_error(name, error)
        form = shown
        status = 400
    else:
        form = form_class(instance=record, editing=record, user=request.user, initial={
            "started": started_token(), "relationship": submission.relationship,
            "reviewer_notes": submission.reviewer_notes, "credit_wanted": submission.credit_wanted,
            "credit_name": submission.credit_name or workflow.profile_display_name(request.user),
            "confirm_criteria": True, "confirm_rights": True,
        })
        status = 200
    return render(request, "feedback/suggest/form.html",
                  form_context(form, submission.kind, submission=submission), status=status)


@login_required
@require_POST
def submission_withdraw(request, pk):
    submission = own_submission(request, pk)
    if workflow.withdraw(request.user, submission):
        messages.success(request, "Your suggestion is withdrawn.")
    else:
        messages.error(request, "This suggestion has already been decided, so it can't be withdrawn.")
    return redirect("feedback:submission_detail", pk=pk)


@login_required
@require_POST
def submission_remove_credit(request, pk):
    submission = own_submission(request, pk)
    workflow.remove_credit(request.user, submission)
    messages.success(request, "Your name won't be shown as the person who suggested it.")
    return redirect("feedback:submission_detail", pk=pk)


@login_required
@require_POST
def submission_send_back(request, pk):
    submission = own_submission(request, pk)
    if workflow.send_back(request.user, submission):
        messages.success(request, "Sent back to the reviewer. Thank you.")
    else:
        messages.error(request, "This suggestion isn't waiting for more information.")
    return redirect("feedback:submission_detail", pk=pk)

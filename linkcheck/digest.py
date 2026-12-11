"""The email sent after every run, to LINK_CHECK_REPORT_EMAILS."""
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from .models import LinkCheck, LinkCheckRun

logger = logging.getLogger(__name__)

ADMIN_LISTS = {
    "tool": ("Tools", "admin:tools_tool_changelist"),
    "resource": ("Resources", "admin:resources_resourceitem_changelist"),
}


def admin_url(name, query=""):
    return f"{settings.SITE_BASE_URL}{reverse(name)}{query}"


def record_name(entry):
    """The record's name, marked if it is a placement that someone is paying for today."""
    record = entry.record
    if entry.kind == "resource":
        return record.title
    today = timezone.localdate()
    paid = (
        record.is_sponsored and record.sponsored_from and record.sponsored_until
        and record.sponsored_from <= today <= record.sponsored_until
    )
    return f"{record.name} [SPONSORED: {record.sponsor_name}]" if paid else record.name


def section(title, entries, link_filter, detail):
    return {
        "title": f"{title} ({len(entries)})",
        "items_list": [{"name": record_name(entry), "detail": detail(entry)} for entry in entries],
        # Only the lists that have something in them
        "links": [
            {"label": label, "url": admin_url(name, f"?link_status={link_filter}")}
            for kind, (label, name) in ADMIN_LISTS.items()
            if link_filter and any(entry.kind == kind for entry in entries)
        ],
    } if entries else None


def link_and_reason(entry):
    return f"{entry.record.url if entry.kind == 'tool' else entry.record.link} - {entry.outcome.reason}"


def sections(report):
    strikes = settings.LINK_CHECK_STRIKES
    return [s for s in [
        section("Newly flagged: now Pending Review and hidden from the site", report.flagged, "auto_flagged",
                lambda e: e.reason),
        section(f"Failing: will be flagged at {strikes} weekly strikes if still broken", report.failing, "failing",
                lambda e: f"{link_and_reason(e)} (strike {e.record.link_fail_count} of {strikes})"),
        section("Recovered: link works again, so Approved again", report.recovered, None,
                lambda e: link_and_reason(e)),
        section("Still flagged and still broken", report.still_flagged, "auto_flagged", lambda e: link_and_reason(e)),
        section("Unsure: please open these by hand", report.unsure, "unsure", lambda e: link_and_reason(e)),
        section("Moved: please update the link", report.moved, "moved",
                lambda e: f"{e.record.url if e.kind == 'tool' else e.record.link} -> {e.outcome.final_url}"),
    ] if s]


def build_digest(run, report):
    """(subject, text, html)"""
    counts = {value: getattr(run, f"{value}_count") for value in LinkCheck.Result.values}
    found = sections(report)
    listed = ", ".join(f"{counts[value]} {label.lower()}" for value, label in LinkCheck.Result.choices)
    if run.status == LinkCheckRun.Status.ABORTED:
        subject, summary = "Link check stopped", f"The link check was stopped. {run.abort_reason}"
    elif found:
        flagged = len(report.flagged)
        subject = f"Link check: {flagged} flagged" if flagged else "Link check: some links need attention"
        summary = f"Link check finished: {listed}."
    else:
        passed = counts["works"] + counts["moved"]
        skipped = f" {counts['not_checked']} had no link to check." if counts["not_checked"] else ""
        subject, summary = "Link check: all links passed", f"All {passed} links passed.{skipped}"
    context = {
        "summary": summary,
        "sections": found,
        "run_url": admin_url("admin:linkcheck_linkcheck_changelist", f"?run__id__exact={run.pk}")
        if found or run.status == LinkCheckRun.Status.ABORTED else "",
    }
    return (
        f"[AMRx Hub] {subject}",
        render_to_string("linkcheck/digest.txt", context).strip() + "\n",
        render_to_string("linkcheck/digest.html", context),
    )


def send_digest(run, report):
    """Email the digest and record whether it went. Never raises: the results are already saved.

    Sent directly rather than with main.mail.send_email_later, whose background
    thread would die when the command exits.
    """
    if not settings.LINK_CHECK_REPORT_EMAILS:
        logger.warning("Link check digest not sent: LINK_CHECK_REPORT_EMAILS is empty")
        return
    try:
        subject, text, html = build_digest(run, report)
        send_mail(subject, text, settings.DEFAULT_FROM_EMAIL, settings.LINK_CHECK_REPORT_EMAILS, html_message=html)
    except Exception:
        logger.exception("Could not send the link check digest")
        return
    run.digest_sent = True
    run.save(update_fields=["digest_sent"])

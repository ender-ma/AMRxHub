"""What happens once every link in a run has been checked: strikes, flagging
and recovery. docs/LINK_CHECKER.md explains the rules; keep the two in step.

Every change is a conditional UPDATE that repeats its own preconditions, so an
admin's edit made during the run is never overwritten.
"""
import re
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.db.models import Case, F, Q, TextField, Value, When
from django.utils import timezone

from .checker import BROKEN, MOVED, NOT_CHECKED, UNSURE, WORKS, normalise, site
from .models import LinkCheck

# Less than a week, so a run that starts a little early still counts, but a
# manual re-run during the week doesn't add a second strike
STRIKE_INTERVAL = timedelta(days=6)
SAFETY_STOP_MIN_URLS = 10
SAFETY_STOP_MIN_SITES = 3  # one big site being down isn't a problem on our side

SYSTEM_EMAIL = "link-checker@amrxhub.invalid"  # .invalid can never receive email
# The whole of an automatic reason, so one that a person has added to doesn't match
AUTOMATIC_REASON = re.compile(r"Automatic: link broken on \d+ weekly checks? \(.+ on \d{1,2} \w{3} \d{4}\)")


@dataclass
class Entry:
    """One record in the digest."""
    kind: str  # "tool" or "resource"
    record: object
    outcome: object
    reason: str = ""


@dataclass
class Report:
    flagged: list = field(default_factory=list)
    failing: list = field(default_factory=list)
    still_flagged: list = field(default_factory=list)
    recovered: list = field(default_factory=list)
    unsure: list = field(default_factory=list)
    moved: list = field(default_factory=list)


def safety_stop(checked):
    """Why the run's results can't be trusted, or ""."""
    results = {target.url: outcome.result for target, outcome in checked if outcome.result != NOT_CHECKED}
    broken = [url for url, result in results.items() if result == BROKEN]
    sites = {site(url) for url in broken}
    if (
        len(results) < SAFETY_STOP_MIN_URLS
        or len(sites) < SAFETY_STOP_MIN_SITES
        or len(broken) <= settings.LINK_CHECK_ABORT_RATIO * len(results)
    ):
        return ""
    return (
        f"{len(broken)} of {len(results)} links, on {len(sites)} sites, came back broken. That is over the "
        f"{settings.LINK_CHECK_ABORT_RATIO:.0%} limit, so the problem is probably on our side (network or DNS). "
        "No strikes were added and no record was changed."
    )


def system_user(email=SYSTEM_EMAIL, first_name="Link", last_name="checker"):
    """The account that the admin log shows for an automatic job's actions
    (by default the link checker's). It can't log in."""
    User = get_user_model()
    return User.objects.filter(email=email).first() or User.objects.create_user(
        email=email, password=None, first_name=first_name, last_name=last_name, is_active=False,
    )


def log_action(record, message):
    LogEntry.objects.create(
        user=system_user(), content_type=ContentType.objects.get_for_model(record), object_id=record.pk,
        object_repr=str(record)[:200], action_flag=CHANGE, change_message=message,
    )


def unchanged(record, link_field):
    """This record, provided that its link is still the one that was checked."""
    return type(record).objects.filter(pk=record.pk, **{link_field: getattr(record, link_field)})


def count_strike(record, link_field, outcome, now):
    """Update the record's strikes. Returns True if this check added one."""
    # Not a record that a person moved to Pending Review or Rejected during the run
    current = unchanged(record, link_field).filter(Q(approval_status="approved") | Q(link_auto_flagged=True))
    if outcome.result in {WORKS, MOVED}:
        current.filter(link_fail_count__gt=0).update(link_fail_count=0)
    elif outcome.result == BROKEN:
        return bool(current.filter(
            Q(link_last_strike_at__isnull=True) | Q(link_last_strike_at__lte=now - STRIKE_INTERVAL)
        ).update(link_fail_count=F("link_fail_count") + 1, link_last_strike_at=now))
    return False


def automatic_reason(kind, record):
    strikes = LinkCheck.objects.filter(
        **{kind: record}, is_strike=True,
    ).order_by("-checked_at")[:record.link_fail_count]
    listed = []
    for check in reversed(strikes):
        day = timezone.localtime(check.checked_at)
        listed.append(f"{check.reason} on {day.day} {day:%b %Y}")
    checks = "check" if len(listed) == 1 else "checks"
    return f"Automatic: link broken on {len(listed)} weekly {checks} ({', '.join(listed)})"


def flag(kind, record, link_field, now):
    """Send an approved record to Pending Review. Returns the reason, or "" if
    the record no longer qualifies."""
    reason = automatic_reason(kind, record)
    flagged = unchanged(record, link_field).filter(
        approval_status="approved", is_active=True, link_fail_count__gte=settings.LINK_CHECK_STRIKES,
    ).update(
        approval_status="pending", link_auto_flagged=True, link_auto_flagged_at=now, rejection_reason=reason,
    )
    if not flagged:
        return ""
    message = f"Link checker: Approved to Pending Review. {reason}"
    if record.rejection_reason:
        message += f'. This replaced the earlier reason: "{record.rejection_reason}"'
    log_action(record, message)
    return reason


def recover(record, link_field):
    """Approve a record again, if the checker flagged it and nobody has decided otherwise."""
    reason = record.rejection_reason
    recovered = unchanged(record, link_field).filter(approval_status="pending", link_auto_flagged=True).update(
        approval_status="approved", link_auto_flagged=False, link_auto_flagged_at=None,
        rejection_reason=Case(
            When(rejection_reason=reason, then=Value("")), default=F("rejection_reason"), output_field=TextField(),
        ) if AUTOMATIC_REASON.fullmatch(reason) else F("rejection_reason"),
    )
    if recovered:
        log_action(record, "Link checker: Pending Review to Approved, because the link works again.")
    return bool(recovered)


def add_strikes(checked, records, sources, now):
    """Update every record's strikes. Returns the targets that gained one."""
    return {
        target for target, outcome in checked
        if target in records and count_strike(records[target], sources[target.kind][1], outcome, now)
    }


def flag_and_recover(checked, records, sources, now):
    """Act on the strikes, and collect what the digest needs."""
    report = Report()
    for target, outcome in checked:
        if target not in records:
            continue
        record, link_field = records[target], sources[target.kind][1]
        record.refresh_from_db()
        entry = Entry(target.kind, record, outcome)
        if outcome.result == UNSURE:
            report.unsure.append(entry)
        elif outcome.result == MOVED:
            report.moved.append(entry)
        if outcome.result in {WORKS, MOVED} and recover(record, link_field):
            report.recovered.append(entry)
        elif outcome.result == BROKEN:
            if record.link_auto_flagged:
                entry.reason = record.rejection_reason
                report.still_flagged.append(entry)
            elif record.link_fail_count >= settings.LINK_CHECK_STRIKES and (
                reason := flag(target.kind, record, link_field, now)
            ):
                entry.reason = reason
                report.flagged.append(entry)
            elif record.approval_status == "approved":
                report.failing.append(entry)
    return report


def current_records(checked, sources):
    """{target: record} for records that still exist and still have the link that was checked."""
    records = {}
    for kind, (model, link_field) in sources.items():
        found = model.objects.in_bulk([target.pk for target, _ in checked if target.kind == kind])
        for target, _ in checked:
            record = found.get(target.pk) if target.kind == kind else None
            if record and normalise(getattr(record, link_field)) == target.url:
                records[target] = record
    return records

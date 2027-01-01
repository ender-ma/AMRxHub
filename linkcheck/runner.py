"""Runs the link checker over the catalogue and saves the results."""
from collections import Counter
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.db.models import Q
from django.utils import timezone

from resources.models import ResourceItem
from tools.models import Tool

from . import actions, digest
from .checker import NOT_CHECKED, Outcome, check_urls, normalise, why_not_checkable
from .models import LinkCheck, LinkCheckRun

# A run still marked "running" after this long has died
STALE_AFTER = timedelta(hours=3)
# A little under a week, so a daily job that starts a few minutes early still
# runs the check on the same day each week. Longer than actions.STRIKE_INTERVAL.
DUE_AFTER = timedelta(days=6, hours=12)
# LinkCheck foreign key -> the model and the field holding its external link
SOURCES = {"tool": (Tool, "url"), "resource": (ResourceItem, "link")}


class RunInProgress(Exception):
    pass


@dataclass(frozen=True)
class Target:
    kind: str  # "tool" or "resource"
    pk: int
    url: str  # normalised


def find_targets():
    """Approved, active records, plus auto-flagged ones so that they can recover."""
    return [
        Target(kind, pk, normalise(url))
        for kind, (model, field) in SOURCES.items()
        for pk, url in model.objects.filter(
            Q(approval_status="approved", is_active=True) | Q(link_auto_flagged=True)
        ).order_by("pk").values_list("pk", field)
    ]


def check_targets(targets, config, limit=None, log=None):
    """[(target, outcome)]. Each distinct URL is requested once."""
    problems = {target.url: why_not_checkable(target.url) for target in targets}
    urls = [url for url, problem in problems.items() if not problem][:limit]
    outcomes = check_urls(urls, config, **({"log": log} if log else {}))
    now = timezone.now()
    for url, problem in problems.items():
        if problem:
            outcomes[url] = Outcome(NOT_CHECKED, problem, checked_at=now)
    return [(target, outcomes[target.url]) for target in targets if target.url in outcomes]


def refuse_if_running():
    if LinkCheckRun.objects.filter(
        status=LinkCheckRun.Status.RUNNING, started_at__gt=timezone.now() - STALE_AFTER,
    ).exists():
        raise RunInProgress("Another link check is still running.")


def is_due():
    """Whether the weekly check should run now. Manual runs don't count, as they
    may cover only a few links; a failed run is tried again the next day."""
    return not LinkCheckRun.objects.filter(
        trigger=LinkCheckRun.Trigger.SCHEDULE, started_at__gt=timezone.now() - DUE_AFTER,
    ).exclude(status=LinkCheckRun.Status.FAILED).exists()


def start_run(trigger):
    refuse_if_running()
    now = timezone.now()
    LinkCheckRun.objects.filter(status=LinkCheckRun.Status.RUNNING).update(
        status=LinkCheckRun.Status.FAILED, finished_at=now, abort_reason="The run stopped without finishing.",
    )
    try:
        with transaction.atomic():
            return LinkCheckRun.objects.create(started_at=now, trigger=trigger)
    except IntegrityError:  # another run started in the same moment
        raise RunInProgress("Another link check is still running.") from None


def save_results(run, checked):
    """Save one LinkCheck per record, then act on the results, all or nothing.

    Returns what the digest needs."""
    now = timezone.now()
    run.abort_reason = actions.safety_stop(checked)
    with transaction.atomic():
        # A record deleted during the run has nothing left to attach a result to
        existing = {
            kind: set(model.objects.filter(pk__in=[t.pk for t, _ in checked if t.kind == kind])
                      .values_list("pk", flat=True))
            for kind, (model, _) in SOURCES.items()
        }
        checked = [(target, outcome) for target, outcome in checked if target.pk in existing[target.kind]]
        # After a safety stop, nothing is acted on
        records = {} if run.abort_reason else actions.current_records(checked, SOURCES)
        strikes = actions.add_strikes(checked, records, SOURCES, now)
        LinkCheck.objects.bulk_create([
            LinkCheck(
                run=run, **{f"{target.kind}_id": target.pk}, url=target.url,
                checked_at=outcome.checked_at, status_code=outcome.status_code, response_ms=outcome.response_ms,
                method=outcome.method, attempts=outcome.attempts, result=outcome.result,
                reason=outcome.reason[:300], final_url=outcome.final_url, is_strike=target in strikes,
            )
            for target, outcome in checked
        ])
        for target, outcome in checked:
            if outcome.result != NOT_CHECKED:
                # update(), not save(): updated_at is public in the API and means a curator's edit
                model = SOURCES[target.kind][0]
                model.objects.filter(pk=target.pk).update(link_checked_at=outcome.checked_at)
        report = actions.flag_and_recover(checked, records, SOURCES, now)
        for result, count in Counter(outcome.result for _, outcome in checked).items():
            setattr(run, f"{result}_count", count)
        run.status = LinkCheckRun.Status.ABORTED if run.abort_reason else LinkCheckRun.Status.COMPLETED
        run.finished_at = timezone.now()
        run.save()
    return report


def prune_old_checks():
    cutoff = timezone.now() - timedelta(days=settings.LINK_CHECK_RETENTION_DAYS)
    return LinkCheck.objects.filter(checked_at__lt=cutoff).delete()[0]


def refresh_connection():
    """The database may drop an idle connection while links are being checked."""
    # Inside a transaction (as in tests), closing the connection would break it
    if not connection.in_atomic_block:
        close_old_connections()


def run_link_check(trigger, config, limit=None):
    run = start_run(trigger)
    try:
        checked = check_targets(find_targets(), config, limit)
        refresh_connection()
        report = save_results(run, checked)
        digest.send_digest(run, report)
        pruned = prune_old_checks()
    except BaseException as error:  # including Ctrl+C: never leave the run marked "running"
        refresh_connection()
        LinkCheckRun.objects.filter(pk=run.pk).update(
            status=LinkCheckRun.Status.FAILED, finished_at=timezone.now(),
            abort_reason=f"{type(error).__name__}: {error}"[:1000],
        )
        raise
    return run, pruned

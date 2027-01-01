"""Check every public tool's and resource's external link.

    python manage.py check_links --url https://example.org/   # one link, nothing saved
    python manage.py check_links --dry-run                    # everything, nothing saved
    python manage.py check_links                              # everything

Runs weekly on Railway, from run_daily_jobs. See docs/LINK_CHECKER.md.
"""
import argparse
from collections import Counter

from django.core.management.base import BaseCommand, CommandError

from linkcheck import runner
from linkcheck.checker import Config, check_urls, normalise, why_not_checkable
from linkcheck.models import LinkCheck, LinkCheckRun


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


class Command(BaseCommand):
    help = "Check the external links of public tools and resources (see docs/LINK_CHECKER.md)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--trigger", choices=LinkCheckRun.Trigger.values, default=LinkCheckRun.Trigger.MANUAL,
            help="What started the run (default: manual).",
        )
        parser.add_argument("--if-due", action="store_true",
                            help="Do nothing if a scheduled check ran in the last week.")
        parser.add_argument("--dry-run", action="store_true", help="Check and print results, saving nothing.")
        parser.add_argument("--limit", type=positive_int, metavar="N", help="Check only the first N distinct URLs.")
        parser.add_argument("--url", help="Check one URL, print every step, and save nothing.")

    def handle(self, *args, trigger, if_due, dry_run, limit, url, **options):
        config = Config.from_settings()
        if url is not None:
            return self.check_one(url, config)
        if if_due and not runner.is_due():
            self.stdout.write("Link check not due: one ran in the last week.")
            return
        try:
            if dry_run:
                runner.refuse_if_running()
                return self.print_results(runner.check_targets(runner.find_targets(), config, limit))
            run, pruned = runner.run_link_check(trigger, config, limit)
        except runner.RunInProgress as error:
            raise CommandError(str(error)) from None
        counts = {result: getattr(run, f"{result}_count") for result in LinkCheck.Result.values}
        self.stdout.write(f"Link check {run.status}: {self.summary(counts)}.")
        if run.abort_reason:
            self.stdout.write(self.style.WARNING(run.abort_reason))
        self.stdout.write("Digest email sent." if run.digest_sent else "Digest email not sent (see the log).")
        if pruned:
            self.stdout.write(f"Deleted {pruned} old results.")

    def check_one(self, url, config):
        url = normalise(url)
        problem = why_not_checkable(url)
        if problem:
            self.stdout.write(f"Result: not_checked ({problem})")
        else:
            check_urls([url], config, log=self.stdout.write)

    def print_results(self, checked):
        for target, outcome in checked:
            self.stdout.write(
                f"{outcome.result:<12}{outcome.status_code or '-':<5}{target.kind} {target.pk}  {target.url}"
                f"  [{outcome.reason}]" + (f"  -> {outcome.final_url}" if outcome.final_url else "")
            )
        counts = Counter(outcome.result for _, outcome in checked)
        self.stdout.write(f"Dry run, nothing saved: {self.summary(counts)}.")

    def summary(self, counts):
        return ", ".join(f"{counts.get(value, 0)} {label.lower()}" for value, label in LinkCheck.Result.choices)

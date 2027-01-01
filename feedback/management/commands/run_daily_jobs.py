"""Every daily job, for one Railway cron service (docs/SUBMISSIONS.md).

    python manage.py run_daily_jobs

The link check is slow, so it goes last, and it runs only once a week
(docs/LINK_CHECKER.md). Each job runs even if an earlier one fails; the command then exits with an
error so Railway shows the run as failed.
"""
import logging

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

logger = logging.getLogger(__name__)

JOBS = [
    ["process_submissions"],
    ["recalculate_stats"],
    ["check_links", "--if-due", "--trigger", "schedule"],
]


class Command(BaseCommand):
    help = "Run the daily jobs: " + ", ".join(job for job, *_ in JOBS) + "."

    def handle(self, *args, **options):
        failed = []
        for job, *arguments in JOBS:
            try:
                call_command(job, *arguments, stdout=self.stdout, stderr=self.stderr)
            except Exception:
                logger.exception("Daily job %s failed", job)
                failed.append(job)
        if failed:
            raise CommandError(f"Failed: {', '.join(failed)}")
        self.stdout.write(self.style.SUCCESS("Daily jobs finished."))

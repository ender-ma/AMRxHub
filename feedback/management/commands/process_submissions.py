"""Daily: remind and close unanswered information requests (docs/SUBMISSIONS.md).

    python manage.py process_submissions
"""
from django.core.management.base import BaseCommand

from feedback.housekeeping import process


class Command(BaseCommand):
    help = ("Send day-10 reminders and close day-14 information requests on public submissions, and delete "
            "uploaded images never attached to one.")

    def handle(self, *args, **options):
        report = process()
        self.stdout.write(f"Submissions: {len(report.reminded)} reminded, {len(report.closed)} closed, "
                          f"{report.uploads_deleted} unused image(s) deleted.")
        if report.failed_emails:
            self.stdout.write(self.style.WARNING(
                f"{len(report.failed_emails)} email(s) could not be sent (see the log)."))

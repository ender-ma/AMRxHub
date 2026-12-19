"""Work out the platform statistics again (also run by run_daily_jobs).

    python manage.py recalculate_stats
"""
from django.core.management.base import BaseCommand

from platform_stats.stats import recalculate


class Command(BaseCommand):
    help = "Work out the platform statistics again and refresh the cache."

    def handle(self, *args, **options):
        stats = recalculate()
        self.stdout.write("Statistics: " + ", ".join(
            f"{stat['label']} {stat['value']}{' (hidden: no data yet)' if stat['hidden'] else ''}"
            for stat in stats))

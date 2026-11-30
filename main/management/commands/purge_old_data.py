"""Delete personal data past its retention period (Privacy Policy section 9).

Run daily, for example from a Railway cron service:
    python manage.py purge_old_data
"""
from datetime import timedelta

from django.conf import settings
from django.core.cache import caches
from django.core.management.base import BaseCommand
from django.db import connection
from django.utils import timezone

from cookie_consent.models import ConsentRecord
from history.models import History
from notifications.models import Notification, NotificationRead
from tools.tracking import salt_key

HISTORY_DAYS = 365
NOTIFICATION_DAYS = 90
CONSENT_DAYS = 3 * 365
SALT_LOOKBACK_DAYS = 14


class Command(BaseCommand):
    help = "Delete history, notifications, consent records and click salts past their retention period."

    def handle(self, *args, **options):
        now = timezone.now()
        counts = {}

        counts["history entries"] = History.objects.filter(
            viewed_on__lt=now - timedelta(days=HISTORY_DAYS)
        ).delete()[0]

        notification_cutoff = now - timedelta(days=NOTIFICATION_DAYS)
        counts["notification read records"] = NotificationRead.objects.filter(
            read_at__lt=notification_cutoff
        ).delete()[0]
        deleted, by_model = Notification.objects.filter(created_at__lt=notification_cutoff).delete()
        counts["notifications"] = by_model.get("notifications.Notification", 0)
        counts["notification read records"] += by_model.get("notifications.NotificationRead", 0)

        counts["consent records"] = ConsentRecord.objects.filter(
            created_at__lt=now - timedelta(days=CONSENT_DAYS)
        ).delete()[0]

        # Destroy every click salt before yesterday's. The database cache only
        # removes expired rows when it is full, so delete them explicitly.
        cache = caches["shared"]
        today = timezone.localdate()
        counts["click salts"] = sum(
            1 for days_ago in range(2, SALT_LOOKBACK_DAYS + 2)
            if cache.delete(salt_key(today - timedelta(days=days_ago)))
        )
        counts["expired shared-cache rows"] = self.delete_expired_cache_rows()

        for label, count in counts.items():
            self.stdout.write(f"Deleted {count} {label}")

    def delete_expired_cache_rows(self):
        table = connection.ops.quote_name(settings.CACHES["shared"]["LOCATION"])
        with connection.cursor() as cursor:
            now = connection.ops.adapt_datetimefield_value(timezone.now().replace(microsecond=0))
            cursor.execute(f"DELETE FROM {table} WHERE expires < %s", [now])
            return cursor.rowcount

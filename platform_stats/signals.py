from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import AnalyticsCountryCount, AnalyticsUpload, PlatformStat
from .stats import clear_cache


@receiver([post_save, post_delete], sender=AnalyticsUpload, dispatch_uid="stats-upload-changed")
@receiver([post_save, post_delete], sender=AnalyticsCountryCount, dispatch_uid="stats-country-changed")
@receiver([post_save, post_delete], sender=PlatformStat, dispatch_uid="stats-stat-changed")
def statistics_changed(sender, **kwargs):
    """Clear the cached numbers once the change is committed (and now, for
    anything reading inside the same transaction)."""
    clear_cache()
    transaction.on_commit(clear_cache)

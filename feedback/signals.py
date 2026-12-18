from django.conf import settings
from django.db.models.signals import pre_delete
from django.dispatch import receiver

from .submissions import clear_credit_for


@receiver(pre_delete, sender=settings.AUTH_USER_MODEL, dispatch_uid="feedback-clear-credit")
def clear_credit_on_account_deletion(sender, instance, **kwargs):
    """Before an account goes, take its name off every "Suggested by" badge."""
    clear_credit_for(instance)

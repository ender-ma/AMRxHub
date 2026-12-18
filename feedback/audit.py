"""Audit-trail entries (task 10.3): the admin log, shown on each object's
History page in the admin."""
from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType


def log(actor, obj, message, flag=CHANGE):
    LogEntry.objects.create(
        user=actor, content_type=ContentType.objects.get_for_model(obj), object_id=str(obj.pk),
        object_repr=str(obj)[:200], action_flag=flag, change_message=message,
    )


__all__ = ["log", "ADDITION", "CHANGE"]

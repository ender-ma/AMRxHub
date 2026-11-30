"""Read state for notifications.

Personal notifications use Notification.is_read. Universal notifications are
shared by every user, so their read state lives in NotificationRead, one row
per user. Every view and template tag goes through these helpers.
"""
from django.db.models import BooleanField, Case, Exists, OuterRef, Q, Value, When
from django.utils import timezone

from .models import Notification, NotificationRead


def visible_to(user):
    """The user's personal notifications and every universal one."""
    return Notification.objects.filter(Q(user=user) | Q(is_universal=True))


def with_read_state(queryset, user):
    """Annotate `user_has_read` on each notification."""
    read_by_user = NotificationRead.objects.filter(user=user, notification=OuterRef('pk'))
    return queryset.annotate(
        user_has_read=Case(
            When(is_universal=True, then=Exists(read_by_user)),
            When(is_read=True, then=Value(True)),
            default=Value(False),
            output_field=BooleanField(),
        )
    )


def unread(user):
    read_by_user = NotificationRead.objects.filter(user=user, notification=OuterRef('pk'))
    return Notification.objects.filter(
        Q(user=user, is_universal=False, is_read=False)
        | Q(is_universal=True) & ~Exists(read_by_user)
    )


def unread_count(user):
    return unread(user).count()


def mark_read(user, notification):
    if notification.is_universal:
        NotificationRead.objects.get_or_create(user=user, notification=notification)
    else:
        notification.mark_as_read()


def mark_all_read(user):
    now = timezone.now()
    Notification.objects.filter(user=user, is_universal=False, is_read=False).update(is_read=True, read_at=now)
    universal_unread = unread(user).filter(is_universal=True).values_list('pk', flat=True)
    NotificationRead.objects.bulk_create(
        [NotificationRead(user=user, notification_id=pk, read_at=now) for pk in universal_unread],
        ignore_conflicts=True,
    )

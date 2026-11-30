from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from django.db import models
from django.contrib.contenttypes.models import ContentType
from django.contrib.contenttypes.fields import GenericForeignKey
from .signals import object_viewed_signal

User = settings.AUTH_USER_MODEL

class History(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    content_type = models.ForeignKey(ContentType, on_delete=models.SET_NULL, null=True)
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey('content_type', 'object_id')
    viewed_on = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user} viewed {self.content_object} on {self.viewed_on.strftime('%Y-%m-%d')}"

    class Meta:
        verbose_name_plural = "Histories"
        ordering = ['-viewed_on']

# Views of the same object by the same user within this window update one row
VIEW_DEDUPE_WINDOW = timedelta(minutes=60)


def record_view(user, obj):
    """Add obj to the user's history, or refresh the time of a view of the
    same object in the last 60 minutes instead of adding a duplicate row."""
    now = timezone.now()
    ct = ContentType.objects.get_for_model(obj)
    recent = History.objects.filter(
        user=user, content_type=ct, object_id=obj.pk, viewed_on__gte=now - VIEW_DEDUPE_WINDOW,
    ).order_by('-viewed_on').first()
    if recent:
        History.objects.filter(pk=recent.pk).update(viewed_on=now)
        return recent
    return History.objects.create(user=user, content_type=ct, object_id=obj.pk)


def object_viewed_receiver(sender, instance, request, **kwargs):
    if request.user.is_authenticated:
        History.objects.create(user=request.user, content_object=instance)

object_viewed_signal.connect(object_viewed_receiver)
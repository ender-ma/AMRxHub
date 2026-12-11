"""Link-check state kept on each tool and resource.

In its own module, not models.py, because tools/models.py and
resources/models.py import it while linkcheck/models.py points back at them.
"""
from django.db import models


class LinkCheckedModel(models.Model):
    """Set by the link checker, never by hand: editable=False keeps every field
    out of admin forms. db_default lets code from before these columns existed
    (a rolled-back deploy) go on creating records."""

    link_checked_at = models.DateTimeField("link last checked", null=True, blank=True, editable=False)
    link_fail_count = models.PositiveSmallIntegerField("link strikes", default=0, db_default=0, editable=False)
    link_last_strike_at = models.DateTimeField(null=True, blank=True, editable=False)
    link_auto_flagged = models.BooleanField(default=False, db_default=False, editable=False)
    link_auto_flagged_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        abstract = True

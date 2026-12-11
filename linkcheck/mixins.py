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

    # For queryset.update() in bulk actions; person_changed() does the same for one record
    PERSON_DECIDED = {"link_auto_flagged": False, "link_auto_flagged_at": None, "link_fail_count": 0}

    def person_changed(self, changed_fields, link_field):
        """Call before saving a person's edit. Human decisions win: changing the
        status clears the checker's flag and strikes, so it won't reverse the
        decision and needs new weekly failures before it flags the record again.
        Strikes also restart for a new link, which has not failed yet."""
        if "approval_status" in changed_fields:
            for name, value in self.PERSON_DECIDED.items():
                setattr(self, name, value)
        elif link_field in changed_fields:
            self.link_fail_count = 0

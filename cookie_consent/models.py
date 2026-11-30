from django.db import models


class ConsentRecord(models.Model):
    """Evidence of one cookie choice.

    Holds no IP address, no user agent and no link to a user account. The
    consent_id is a random UUID kept in the visitor's amrx_consent cookie, so a
    visitor can be matched to their own records only by someone who has the
    cookie.
    """

    ACTION_CHOICES = [
        ("accept_all", "Accept all"),
        ("reject", "Reject optional"),
        ("customise", "Customise"),
        ("withdraw", "Withdraw"),
        ("acknowledge", "Acknowledge (essential cookies only)"),
    ]

    consent_id = models.UUIDField(db_index=True)
    analytics = models.BooleanField(default=False)
    policy_version = models.CharField(max_length=20)
    action = models.CharField(max_length=20, choices=ACTION_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_action_display()} ({self.created_at:%Y-%m-%d})"

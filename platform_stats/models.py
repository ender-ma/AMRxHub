"""Platform statistics (roadmap 5.1).

Five numbers for the About page. Registrations, tools and resources are
counted from the database. Page views and countries come from figures staff
copy out of Umami and upload in the admin (Umami Cloud's free plan has no API).
Staff can adjust or override any number.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


def short_date(day):
    """1 Jun 2026 (strftime's %-d isn't available on Windows)."""
    return f"{day.day} {day:%b %Y}"


class PlatformStat(models.Model):
    class Key(models.TextChoices):
        VIEWS = "views", "Page views"
        REGISTRATIONS = "registrations", "Registered users"
        TOOLS = "tools", "Tools"
        RESOURCES = "resources", "Resources"
        COUNTRIES = "countries", "Countries"

    class Source(models.TextChoices):
        DATABASE = "database", "Counted from the database"
        UPLOADS = "uploads", "Uploaded analytics figures"

    class Mode(models.TextChoices):
        AUTOMATIC = "automatic", "Automatic"
        MANUAL = "manual", "Manual"

    key = models.CharField(max_length=20, choices=Key.choices, unique=True, editable=False)
    label = models.CharField(max_length=100)
    order = models.PositiveSmallIntegerField(default=0)
    source = models.CharField(max_length=20, choices=Source.choices, editable=False)
    mode = models.CharField(max_length=20, choices=Mode.choices, default=Mode.AUTOMATIC,
                            help_text="Manual shows the manual value instead of the automatic one.")
    automatic_value = models.BigIntegerField(default=0, editable=False,
                                             help_text="The last value worked out automatically.")
    adjustment = models.BigIntegerField(
        default=0, help_text="Added to the automatic value, for example page views before tracking began.")
    manual_value = models.BigIntegerField(null=True, blank=True, help_text="Shown in manual mode.")
    calculated_at = models.DateTimeField(null=True, blank=True, editable=False,
                                         verbose_name="last worked out")
    note = models.TextField(blank=True, help_text="For staff only.")
    show_on_site = models.BooleanField(default=True, help_text="Untick to hide this number from the site.")

    class Meta:
        ordering = ["order"]
        verbose_name = "platform statistic"

    def __str__(self):
        return self.label

    def clean(self):
        super().clean()
        if self.mode == self.Mode.MANUAL and self.manual_value is None:
            raise ValidationError({"manual_value": "Enter the manual value, or switch back to automatic."})
        if self.manual_value is not None and self.manual_value < 0:
            raise ValidationError({"manual_value": "The manual value can't be negative."})

    def displayed_value(self, automatic=None):
        """The manual value in manual mode, otherwise the automatic value plus the adjustment."""
        if self.mode == self.Mode.MANUAL and self.manual_value is not None:
            return self.manual_value
        automatic = self.automatic_value if automatic is None else automatic
        return automatic + self.adjustment


class AnalyticsUpload(models.Model):
    """One period of figures copied from Umami."""

    period_start = models.DateField()
    period_end = models.DateField(help_text="Inclusive.")
    page_views = models.PositiveBigIntegerField(null=True, blank=True)
    visitors = models.PositiveIntegerField(null=True, blank=True)
    source = models.CharField(max_length=100, default="Umami Cloud")
    note = models.TextField(blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    blank=True, editable=False, related_name="analytics_uploads")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-period_start"]
        verbose_name = "analytics upload"
        constraints = [
            models.CheckConstraint(condition=Q(period_end__gte=F("period_start")),
                                   name="analytics_upload_end_after_start"),
        ]

    def __str__(self):
        return f"{short_date(self.period_start)} to {short_date(self.period_end)}"

    @classmethod
    def overlapping(cls, start, end, exclude=None):
        uploads = cls.objects.filter(period_start__lte=end, period_end__gte=start)
        if exclude is not None and exclude.pk:
            uploads = uploads.exclude(pk=exclude.pk)
        return uploads


class AnalyticsCountryCount(models.Model):
    upload = models.ForeignKey(AnalyticsUpload, on_delete=models.CASCADE, related_name="countries")
    country_code = models.CharField(max_length=2, help_text="ISO 3166-1 alpha-2.")
    visitors = models.PositiveIntegerField()

    class Meta:
        ordering = ["-visitors", "country_code"]
        constraints = [
            models.UniqueConstraint(fields=["upload", "country_code"], name="analytics_country_once_per_upload"),
        ]

    def __str__(self):
        return f"{self.country_code}: {self.visitors}"

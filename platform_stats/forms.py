from datetime import timedelta

from django import forms
from django.contrib.admin.widgets import AdminDateWidget
from django.db import transaction
from django.utils import timezone

from feedback.audit import ADDITION, CHANGE, log

from .countries import country_name, parse
from .models import AnalyticsCountryCount, AnalyticsUpload, PlatformStat, short_date
from .stats import clear_cache

MAX_FILE_BYTES = 1024 * 1024
LONG_PERIOD_DAYS = 92


class OverlapError(Exception):
    pass


def overlap_message(uploads):
    periods = ", ".join(str(upload) for upload in uploads[:5])
    return f"This period overlaps an upload that already exists ({periods}). Edit that upload instead, or " \
           "choose dates that don't overlap."


class UploadForm(forms.ModelForm):
    """Figures copied from Umami for one period, and its countries."""

    countries_file = forms.FileField(
        label="Countries as a CSV file", required=False,
        widget=forms.ClearableFileInput(attrs={"accept": ".csv,.txt,text/csv,text/plain"}),
        help_text="One country per line: a name or two-letter code, then the number of visitors.",
    )
    countries_text = forms.CharField(
        label="Or paste the countries", required=False, widget=forms.Textarea(attrs={"rows": 12, "cols": 60}),
        help_text="Copy Umami's Countries table and paste it here, or type one country per line, "
                  "for example: Nigeria, 1234",
    )
    leave_out = forms.BooleanField(label="Leave out the lines listed", required=False)

    class Meta:
        model = AnalyticsUpload
        fields = ["period_start", "period_end", "page_views", "visitors", "source", "note"]
        widgets = {"period_start": AdminDateWidget, "period_end": AdminDateWidget,
                   "note": forms.Textarea(attrs={"rows": 3, "cols": 60})}
        labels = {"page_views": "Total page views (optional)", "visitors": "Total visitors (optional)"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.parsed = parse("")
        self.warnings = []

    def clean_countries_file(self):
        file = self.cleaned_data.get("countries_file")
        if not file:
            return None
        if file.size > MAX_FILE_BYTES:
            raise forms.ValidationError("The file is too large. The most we accept is 1 MB.")
        raw = file.read()
        for encoding in ("utf-8-sig", "cp1252"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        raise forms.ValidationError("We couldn't read the file. Please save it as CSV (UTF-8).")

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("period_start"), cleaned.get("period_end")
        if start and end:
            if end < start:
                self.add_error("period_end", "The end can't be before the start.")
            elif end > timezone.localdate():
                self.add_error("period_end", "The end can't be in the future.")
            else:
                overlapping = list(AnalyticsUpload.overlapping(start, end, exclude=self.instance))
                if overlapping:
                    self.add_error(None, overlap_message(overlapping))

        file_text, pasted = cleaned.get("countries_file"), (cleaned.get("countries_text") or "").strip()
        if file_text and pasted:
            self.add_error("countries_text", "Give the countries as a file or as pasted text, not both.")
            return cleaned
        self.parsed = parse(file_text or pasted)
        for code, lines in self.parsed.duplicates:
            self.add_error(None, f"{country_name(code)} ({code}) is listed more than once: lines "
                                 f"{', '.join(map(str, lines))}. Give each country once.")
        if self.parsed.problems and not cleaned.get("leave_out"):
            self.add_error("leave_out", "Some lines couldn't be read (listed above). Fix them, or tick "
                                        "'Leave out the lines listed' to continue without them.")
        self.warnings = self.find_warnings(cleaned, start, end)
        return cleaned

    def find_warnings(self, cleaned, start, end):
        warnings = []
        if cleaned.get("page_views") == 0:
            warnings.append("Page views are 0.")
        if start and end and (end - start) + timedelta(days=1) > timedelta(days=LONG_PERIOD_DAYS):
            warnings.append(f"The period is {(end - start).days + 1} days long, more than {LONG_PERIOD_DAYS}.")
        visitors = cleaned.get("visitors")
        if visitors is not None and self.parsed.total_visitors > visitors:
            warnings.append(f"The visitors across countries add up to {self.parsed.total_visitors:,}, more than "
                            f"the total visitors given ({visitors:,}).")
        if not self.parsed.rows:
            warnings.append("No countries are given.")
        return warnings

    def country_rows(self):
        return [{"line": row.line, "code": row.code, "name": country_name(row.code), "visitors": row.visitors}
                for row in self.parsed.rows]

    def save_upload(self, user):
        """Save the upload and its countries in one transaction. The overlap
        check runs again with uploads saving one at a time, so two staff
        uploading at once can't both get in."""
        upload, cleaned = self.instance, self.cleaned_data
        creating = upload.pk is None
        with transaction.atomic():
            # Locking one fixed row makes uploads save one at a time; locking
            # the uploads compared against can't stop two inserts into a gap
            PlatformStat.objects.select_for_update().filter(key=PlatformStat.Key.VIEWS).first()
            overlapping = list(AnalyticsUpload.overlapping(cleaned["period_start"], cleaned["period_end"],
                                                           exclude=upload))
            if overlapping:
                raise OverlapError(overlap_message(overlapping))
            if creating:
                upload.uploaded_by = user
            upload.save()
            upload.countries.all().delete()
            AnalyticsCountryCount.objects.bulk_create(
                AnalyticsCountryCount(upload=upload, country_code=row.code, visitors=row.visitors)
                for row in self.parsed.rows
            )
            left_out = len(self.parsed.problems)
            views = "no page views" if upload.page_views is None else f"{upload.page_views:,} page views"
            message = (f"{'Uploaded' if creating else 'Edited'} analytics figures for {upload}: "
                       f"{views}, {len(self.parsed.rows)} countries"
                       + (f", {left_out} line(s) left out." if left_out else "."))
            log(user, upload, message, ADDITION if creating else CHANGE)
            transaction.on_commit(clear_cache)
        return upload


def initial_countries_text(upload):
    return "\n".join(f"{country.country_code},{country.visitors}"
                     for country in upload.countries.order_by("-visitors", "country_code"))


def coverage(uploads):
    """('1 Jun 2026', '30 Nov 2026', [months with no upload]) or None."""
    uploads = list(uploads.order_by("period_start"))
    if not uploads:
        return None
    first, last = uploads[0].period_start, max(upload.period_end for upload in uploads)
    missing = []
    year, month = first.year, first.month
    while (year, month) <= (last.year, last.month):
        month_start = first.replace(year=year, month=month, day=1)
        next_month = month_start.replace(year=year + month // 12, month=month % 12 + 1)
        month_end = next_month - timedelta(days=1)
        if not any(u.period_start <= month_end and u.period_end >= month_start for u in uploads):
            missing.append(f"{month_start:%B %Y}")
        year, month = next_month.year, next_month.month
    return short_date(first), short_date(last), missing

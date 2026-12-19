"""Working out the platform statistics, cached for 10 minutes in the shared cache.

The cache is cleared whenever an upload or a statistic changes (signals.py),
so the About page always shows a staff change straight away.
"""
from django.contrib.auth import get_user_model
from django.core.cache import caches
from django.db.models import Max, Q, Sum
from django.utils import timezone

from resources.models import ResourceItem
from tools.models import Tool

from .models import AnalyticsCountryCount, AnalyticsUpload, PlatformStat, short_date

CACHE_KEY = "platform-stats:v3"
CACHE_SECONDS = 10 * 60
SYSTEM_EMAIL_DOMAIN = ".invalid"  # the link checker's and housekeeping accounts; .invalid never receives email
K = PlatformStat.Key


def cache():
    return caches["shared"]


def clear_cache():
    cache().delete(CACHE_KEY)


def registrations():
    """Active accounts, verified or not, except staff, superusers and system accounts."""
    return (get_user_model().objects.filter(is_active=True, is_staff=False, is_superuser=False)
            .exclude(email__iendswith=SYSTEM_EMAIL_DOMAIN).count())


def automatic_values():
    """{key: value} worked out now, plus facts about the uploads."""
    uploads = AnalyticsUpload.objects.aggregate(
        views=Sum("page_views"), latest=Max("period_end"),
        views_latest=Max("period_end", filter=Q(page_views__isnull=False)),
    )
    values = {
        K.VIEWS: uploads["views"] or 0,
        K.REGISTRATIONS: registrations(),
        K.TOOLS: Tool.public.count(),
        K.RESOURCES: ResourceItem.public.count(),
        K.COUNTRIES: (AnalyticsCountryCount.objects.filter(visitors__gte=1)
                      .values("country_code").distinct().count()),
    }
    # The last day each uploads number has figures for: page views are optional in an upload
    data_until = {K.VIEWS: uploads["views_latest"], K.COUNTRIES: uploads["latest"]}
    return values, data_until


def compact(number):
    """1,240 -> 1.2k, 12,400 -> 12k, 1,500,000 -> 1.5M. Rounded down, so a
    number is never shown larger than it is."""
    for size, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "k")):
        if abs(number) >= size:
            scaled = number / size
            if abs(scaled) < 10:
                text = f"{int(scaled * 10) / 10:.1f}".removesuffix(".0")
            else:
                text = str(int(scaled))
            return text + suffix
    return f"{number:,}"


def build():
    values, data_until = automatic_values()
    now = timezone.now()
    stats = []
    for stat in PlatformStat.objects.all():
        automatic = values.get(stat.key, 0)
        # Recalculating writes only these two fields: never the mode, adjustment or manual value
        PlatformStat.objects.filter(pk=stat.pk).update(automatic_value=automatic, calculated_at=now)
        manual = stat.mode == PlatformStat.Mode.MANUAL and stat.manual_value is not None
        from_uploads = stat.source == PlatformStat.Source.UPLOADS
        latest_end = data_until.get(stat.key)
        if from_uploads:
            note = "From our analytics"
            note += f", up to {short_date(latest_end)}." if latest_end else "."
            note += " Counts only visitors who allow analytics."
        else:
            note = "Live count."
        value = stat.displayed_value(automatic)
        stats.append({
            "key": stat.key, "label": stat.label, "value": value, "display": compact(value), "note": note,
            "automatic": automatic,
            "from_uploads": from_uploads, "latest_end_date": latest_end,
            # Hidden when staff turned it off, or with no data yet (an uploads number with no
            # uploaded figures and no manual value), so it never shows as 0
            "hidden": not stat.show_on_site or (from_uploads and latest_end is None and not manual),
        })
    return stats


def join_labels(labels):
    """['Registered users', 'Tools', 'Resources'] -> 'Registered users, tools and resources'."""
    words = [labels[0]] + [label[:1].lower() + label[1:] for label in labels[1:]]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def footnotes(stats):
    """One line for the live counts and one for the analytics figures shown."""
    notes = []
    live = [stat["label"] for stat in stats if not stat["from_uploads"]]
    uploaded = [stat for stat in stats if stat["from_uploads"]]
    if live:
        notes.append(f"Live counts: {lower_first(join_labels(live))}.")
    if uploaded:
        dates = [stat["latest_end_date"] for stat in uploaded if stat["latest_end_date"]]
        latest = short_date(max(dates)) if dates else ""
        period = f" up to {latest}" if latest else ""
        notes.append(f"From our analytics{period}, counting only visitors who allow analytics: "
                     f"{lower_first(join_labels([stat['label'] for stat in uploaded]))}.")
    return notes


def lower_first(text):
    return text[:1].lower() + text[1:]


def all_stats():
    """Every statistic, hidden ones included (for the admin)."""
    stats = cache().get(CACHE_KEY)
    if stats is None:
        stats = build()
        cache().set(CACHE_KEY, stats, CACHE_SECONDS)
    return stats


def public_stats():
    return [stat for stat in all_stats() if not stat["hidden"]]


def recalculate():
    clear_cache()
    return all_stats()

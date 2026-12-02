"""Anonymous tool-click tracking and the statistics built on it.

resources.tracking reuses the visitor hash, so both share one daily salt.

No IP address or account is stored. Unique visitors are counted with a random
daily value that is destroyed after a day.
"""
import hashlib
import secrets
from datetime import timedelta

from django.core.cache import caches
from django.db.models import Count, F, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from main.net import client_ip

from .models import Tool, ToolClick

# Repeat clicks on the same tool by the same visitor within this window count once
DEDUPE_SECONDS = 10 * 60

# Each day's salt outlives the day slightly, then expires. purge_old_data also
# deletes old salts, because the database cache never removes expired rows itself.
SALT_TIMEOUT = 26 * 60 * 60
SALT_KEY = 'tool-click-salt:{}'

BOT_MARKERS = (
    'bot', 'crawl', 'spider', 'slurp', 'preview', 'facebookexternalhit',
    'curl', 'wget', 'python-requests', 'httpclient', 'headless',
)


def salt_key(day):
    return SALT_KEY.format(day.isoformat())


def daily_salt(day=None):
    """Today's random salt. cache.add() means the first worker to ask creates
    it and every other worker reads the same value."""
    key = salt_key(day or timezone.localdate())
    cache = caches['shared']
    cache.add(key, secrets.token_hex(32), timeout=SALT_TIMEOUT)
    salt = cache.get(key)
    if salt is None:  # expired between add() and get()
        salt = secrets.token_hex(32)
        cache.set(key, salt, timeout=SALT_TIMEOUT)
    return salt


def visitor_hash(request):
    """sha256(daily salt + IP + browser). Once the day's salt is destroyed,
    nobody can link the hash back to a visitor, and the IP is never stored."""
    raw = daily_salt() + client_ip(request) + request.META.get('HTTP_USER_AGENT', '')
    return hashlib.sha256(raw.encode()).hexdigest()


def is_bot(request):
    agent = request.META.get('HTTP_USER_AGENT', '').lower()
    return not agent or any(marker in agent for marker in BOT_MARKERS)


def record_tool_click(request, tool):
    """Record an anonymous click. Returns True if it was counted."""
    if is_bot(request):
        return False
    visitor = visitor_hash(request)
    # Shared cache, so every worker agrees on what counts as a repeat
    if not caches['shared'].add(f'tool-click:{tool.pk}:{visitor}', True, timeout=DEDUPE_SECONDS):
        return False
    ToolClick.objects.create(tool=tool, visitor_hash=visitor)
    Tool.objects.filter(pk=tool.pk).update(click_count=F('click_count') + 1)
    return True


def period_starts():
    """Start of today, the last 7 days and the last 30 days (local time)."""
    now = timezone.localtime()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return {
        'today': today,
        'week': today - timedelta(days=6),
        'month': today - timedelta(days=29),
    }


def click_statistics(top_n=10):
    starts = period_starts()
    clicks = ToolClick.objects.all()

    periods = []
    for key, label in (('today', 'Today'), ('week', 'Last 7 days'), ('month', 'Last 30 days')):
        in_period = clicks.filter(timestamp__gte=starts[key])
        top_tools = (
            in_period.values('tool__id', 'tool__name', 'tool__category__name')
            .annotate(total=Count('id'))
            .order_by('-total', 'tool__name')[:top_n]
        )
        periods.append({
            'label': label,
            'clicks': in_period.count(),
            'visitors': in_period.exclude(visitor_hash='').values('visitor_hash').distinct().count(),
            'top_tools': list(top_tools),
        })

    daily = {
        row['day']: row['total']
        for row in clicks.filter(timestamp__gte=starts['month'])
        .annotate(day=TruncDate('timestamp'))
        .values('day')
        .annotate(total=Count('id'))
    }
    first_day = starts['month'].date()
    trend = [
        {'day': first_day + timedelta(days=i), 'total': daily.get(first_day + timedelta(days=i), 0)}
        for i in range(30)
    ]
    peak = max((d['total'] for d in trend), default=0) or 1
    for d in trend:
        d['percent'] = round(d['total'] * 100 / peak)

    categories = (
        clicks.filter(timestamp__gte=starts['month'])
        .values('tool__category__name')
        .annotate(total=Count('id'))
        .order_by('-total')
    )

    unused = (
        Tool.objects.filter(is_active=True, approval_status='approved')
        .annotate(recent=Count('clicks', filter=Q(clicks__timestamp__gte=starts['month'])))
        .filter(recent=0)
        .order_by('name')
        .values('id', 'name')
    )

    return {
        'periods': periods,
        'trend': trend,
        'trend_peak': peak,
        'categories': list(categories),
        'unused_tools': list(unused),
        'all_time': clicks.count(),
    }

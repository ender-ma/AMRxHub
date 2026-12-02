"""Anonymous resource-click tracking and the statistics built on it.

Works the same way as tool clicks and reuses their visitor hash and daily
salt, so no IP address or account is stored here either.
"""
from datetime import timedelta

from django.core.cache import caches
from django.db.models import Count, F, Q
from django.db.models.functions import TruncDate

from tools.tracking import DEDUPE_SECONDS, is_bot, period_starts, visitor_hash

from .models import ResourceClick, ResourceItem


def record_resource_click(request, resource):
    """Record an anonymous click. Returns True if it was counted."""
    if is_bot(request):
        return False
    visitor = visitor_hash(request)
    # Shared cache, so every worker agrees on what counts as a repeat
    if not caches['shared'].add(f'resource-click:{resource.pk}:{visitor}', True, timeout=DEDUPE_SECONDS):
        return False
    ResourceClick.objects.create(resource=resource, visitor_hash=visitor)
    ResourceItem.objects.filter(pk=resource.pk).update(click_count=F('click_count') + 1)
    return True


def click_statistics(top_n=10):
    starts = period_starts()
    clicks = ResourceClick.objects.all()

    periods = []
    for key, label in (('today', 'Today'), ('week', 'Last 7 days'), ('month', 'Last 30 days')):
        in_period = clicks.filter(timestamp__gte=starts[key])
        top_resources = (
            in_period.values('resource__id', 'resource__title', 'resource__category__name')
            .annotate(total=Count('id'))
            .order_by('-total', 'resource__title')[:top_n]
        )
        periods.append({
            'label': label,
            'clicks': in_period.count(),
            'visitors': in_period.exclude(visitor_hash='').values('visitor_hash').distinct().count(),
            'top_resources': list(top_resources),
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
        .values('resource__category__name')
        .annotate(total=Count('id'))
        .order_by('-total')
    )

    # Only items visitors can actually click: published, with a link or a PDF
    unused = (
        ResourceItem.objects.filter(approval_status='approved', is_active=True, category__is_active=True)
        .exclude(Q(link='') & (Q(pdf_file='') | Q(pdf_file__isnull=True)))
        .annotate(recent=Count('clicks', filter=Q(clicks__timestamp__gte=starts['month'])))
        .filter(recent=0)
        .order_by('title')
        .values('id', 'title')
    )

    return {
        'periods': periods,
        'trend': trend,
        'trend_peak': peak,
        'categories': list(categories),
        'unused_resources': list(unused),
        'all_time': clicks.count(),
    }

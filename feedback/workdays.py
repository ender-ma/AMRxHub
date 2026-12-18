"""Working days (Monday to Friday) for the review time targets."""
from datetime import timedelta

from django.utils import timezone


def working_days_between(start, end=None):
    """Whole working days from `start` to `end` (default now), not counting
    the start day: something submitted on Friday is 1 working day old on Monday."""
    end = end or timezone.now()
    start_day, end_day = timezone.localdate(start), timezone.localdate(end)
    days, day = 0, start_day
    while day < end_day:
        day += timedelta(days=1)
        if day.weekday() < 5:
            days += 1
    return days

"""Rate limits for the public API, per client IP address.

Railway's edge overwrites X-Real-IP with the real client address on every
request, while the number of proxies that append to X-Forwarded-For isn't
fixed. So clients are identified by X-Real-IP and X-Forwarded-For is never
trusted. Without X-Real-IP (local development, tests) DRF's own method is
used; with NUM_PROXIES = 0 in settings that returns REMOTE_ADDR.

Counts are kept in the "api" database cache, which every Gunicorn worker
shares and which survives deploys. Rates come from API_THROTTLE_BURST and
API_THROTTLE_SUSTAINED (see REST_FRAMEWORK in settings).
"""
from django.conf import settings
from django.core.cache import caches
from rest_framework.throttling import AnonRateThrottle


class RealIPRateThrottle(AnonRateThrottle):
    @property
    def cache(self):
        return caches[settings.API_CACHE_ALIAS]

    def get_ident(self, request):
        real_ip = request.META.get("HTTP_X_REAL_IP", "").strip()
        return real_ip or super().get_ident(request)


class BurstRateThrottle(RealIPRateThrottle):
    scope = "api_burst"


class SustainedRateThrottle(RealIPRateThrottle):
    scope = "api_sustained"

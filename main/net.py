"""Proxy-aware client IP lookup.

Railway's proxy appends the address it received the request from to
X-Forwarded-For. Everything to the left of that entry was sent by the visitor
and can be forged, so only the entry TRUSTED_PROXY_COUNT places from the
right is trusted.
"""
from django.conf import settings


def client_ip(request):
    """Return the visitor's IP address, or an empty string if unknown."""
    proxy_count = getattr(settings, "TRUSTED_PROXY_COUNT", 1)
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if proxy_count > 0 and forwarded:
        entries = [entry.strip() for entry in forwarded.split(",") if entry.strip()]
        if len(entries) >= proxy_count:
            return entries[-proxy_count]
    return request.META.get("REMOTE_ADDR", "")


def real_client_ip(request):
    """The visitor's IP address from X-Real-IP, which Railway's edge sets on
    every request (see api/throttling.py). Falls back to client_ip() where the
    header is missing, as in local development and tests."""
    return request.META.get("HTTP_X_REAL_IP", "").strip() or client_ip(request)

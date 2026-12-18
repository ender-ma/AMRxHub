"""Small fixed-window rate limiter backed by the `shared` cache.

The `shared` cache is a database cache, so every Gunicorn worker sees the same
counters. Identifiers (emails, IP addresses) are hashed before they are used
in cache keys, so the cache table never holds them in plain text.
"""
import hashlib
import time

from django.core.cache import caches

from .net import client_ip, real_client_ip


def _key(scope, identifier, window):
    digest = hashlib.sha256(f"{scope}|{identifier}".encode()).hexdigest()
    bucket = int(time.time() // window)
    return f"ratelimit:{scope}:{digest}:{bucket}"


def allow(scope, identifier, limit, window):
    """Count one hit and return True while the identifier is within `limit`
    hits per `window` seconds. The cache's incr() resets the timeout, so the
    window is part of the key instead."""
    cache = caches["shared"]
    key = _key(scope, str(identifier).strip().lower(), window)
    if cache.add(key, 1, timeout=window):
        return True
    count = (cache.get(key) or 0) + 1
    cache.set(key, count, timeout=window)
    return count <= limit


def allow_ip(request, scope, limit, window):
    return allow(scope, client_ip(request) or "unknown", limit, window)


def allow_real_ip(request, scope, limit, window):
    """Like allow_ip(), but identifies the visitor by X-Real-IP."""
    return allow(scope, real_client_ip(request) or "unknown", limit, window)

"""Receive Content-Security-Policy violation reports and log them.

Browsers POST a JSON report whenever the report-only policy would have blocked
something. Each one is logged as "CSP violation ..." for Railway's log search.
Query strings are dropped from URLs so tokens or emails never reach the logs.
"""
import json
import logging
from urllib.parse import urlsplit, urlunsplit

from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from main import ratelimit

logger = logging.getLogger("csp")

MAX_REPORT_BYTES = 10_000
REPORT_LIMIT = (60, 60 * 60)  # per IP per hour


def _strip_query(url):
    if not isinstance(url, str) or "://" not in url:
        return str(url or "")[:200]
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))[:200]


@csrf_exempt  # browsers send reports without a CSRF token
@require_POST
def csp_report(request):
    if len(request.body) > MAX_REPORT_BYTES or not ratelimit.allow_ip(request, "csp-report", *REPORT_LIMIT):
        return HttpResponse(status=204)
    try:
        data = json.loads(request.body)
    except ValueError:
        return HttpResponse(status=400)
    report = data.get("csp-report", data) if isinstance(data, dict) else {}
    if isinstance(report, dict):
        logger.warning(
            "CSP violation: %s blocked %s on %s",
            str(report.get("effective-directive") or report.get("violated-directive") or "?")[:60],
            _strip_query(report.get("blocked-uri")),
            _strip_query(report.get("document-uri")),
        )
    return HttpResponse(status=204)

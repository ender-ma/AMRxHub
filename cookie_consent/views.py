import json
import uuid

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from main import ratelimit

from .models import ConsentRecord

ACTIONS = {choice for choice, _ in ConsentRecord.ACTION_CHOICES}
CONSENT_LIMIT = (60, 60 * 60)  # per IP per hour; generous for shared campus networks


@require_POST
def record_consent(request):
    """Store a cookie choice. CSRF-protected: the dialog sends the token from
    its {% csrf_token %} input as the X-CSRFToken header."""
    if not ratelimit.allow_ip(request, "cookie-consent", *CONSENT_LIMIT):
        return JsonResponse({"ok": False}, status=429)
    try:
        data = json.loads(request.body)
        consent_id = uuid.UUID(str(data["consent_id"]))
        action = data["action"]
        analytics = data["analytics"]
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok": False}, status=400)
    if action not in ACTIONS or not isinstance(analytics, bool):
        return JsonResponse({"ok": False}, status=400)

    ConsentRecord.objects.create(
        consent_id=consent_id,
        analytics=analytics and action != "acknowledge",
        policy_version=settings.COOKIE_POLICY_VERSION,
        action=action,
    )
    return JsonResponse({"ok": True}, status=201)

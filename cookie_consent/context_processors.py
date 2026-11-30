from django.conf import settings


def consent(request):
    """Umami settings and policy versions for the cookie dialog."""
    return {
        "UMAMI_WEBSITE_ID": settings.UMAMI_WEBSITE_ID,
        "UMAMI_SCRIPT_URL": settings.UMAMI_SCRIPT_URL,
        "ANALYTICS_ENABLED": bool(settings.UMAMI_WEBSITE_ID and settings.UMAMI_SCRIPT_URL),
        "COOKIE_POLICY_VERSION": settings.COOKIE_POLICY_VERSION,
        "LEGAL_TERMS_VERSION": settings.LEGAL_TERMS_VERSION,
    }

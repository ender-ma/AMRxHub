from django.conf import settings

from .version import get_version

OUTSIDE_NIGERIA = "Outside Nigeria"


def legal(request):
    """Details the policy pages fill in. Empty values fall back so no
    placeholder ever reaches the live site."""
    return {
        "LEGAL_ENTITY_NAME": settings.LEGAL_ENTITY_NAME,
        "LEGAL_ADDRESS": settings.LEGAL_ADDRESS,
        "CONTACT_EMAIL": settings.CONTACT_EMAIL,
        "HOSTING_REGION": settings.HOSTING_REGION or OUTSIDE_NIGERIA,
        "DATABASE_REGION": settings.DATABASE_REGION or OUTSIDE_NIGERIA,
        "ANALYTICS_REGION": settings.ANALYTICS_REGION or OUTSIDE_NIGERIA,
        "LEGAL_LAST_UPDATED": settings.LEGAL_LAST_UPDATED,
        "SITE_VERSION": get_version(),  # for the footer; empty until CHANGELOG.md has a numbered release
    }

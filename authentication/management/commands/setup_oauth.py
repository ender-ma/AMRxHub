import os

from django.conf import settings
from django.contrib.sites.models import Site
from django.core.management.base import BaseCommand

DEFAULT_SITE_DOMAIN = "amrxhub.helixbiogeninstitute.org"


class Command(BaseCommand):
    help = "Sets the domain of the Site that SITE_ID points to, for allauth's OAuth callbacks"

    def handle(self, *args, **options):
        site_domain = os.environ.get("SITE_DOMAIN", "").strip() or DEFAULT_SITE_DOMAIN
        site, created = Site.objects.update_or_create(
            pk=settings.SITE_ID,
            defaults={"domain": site_domain, "name": "AMRx Hub"},
        )
        action = "Created" if created else "Updated"
        self.stdout.write(self.style.SUCCESS(f"{action} site: {site.domain} (id={site.id})"))

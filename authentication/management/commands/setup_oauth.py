import os

from django.conf import settings
from django.contrib.sites.models import Site
from django.core.management.base import BaseCommand

DEFAULT_SITE_DOMAIN = "amrxhub.helixbiogeninstitute.org"


class Command(BaseCommand):
    help = "Sets the domain of the Site that SITE_ID points to, for allauth's OAuth callbacks"

    def handle(self, *args, **options):
        site_domain = os.environ.get("SITE_DOMAIN", "").strip() or DEFAULT_SITE_DOMAIN

        # Site.domain is unique. If another row already holds the domain, writing
        # it onto the SITE_ID row would fail and abort the deploy. Leave the data
        # alone (deleting a Site is not this command's call) and say how to fix it.
        other = Site.objects.filter(domain=site_domain).exclude(pk=settings.SITE_ID).first()
        if other:
            self.stdout.write(self.style.WARNING(
                f"Site {site_domain} already exists with id={other.pk}, but SITE_ID={settings.SITE_ID}. "
                f"Nothing changed. Set the SITE_ID environment variable to {other.pk}."
            ))
            return

        site, created = Site.objects.update_or_create(
            pk=settings.SITE_ID,
            defaults={"domain": site_domain, "name": "AMRx Hub"},
        )
        action = "Created" if created else "Updated"
        self.stdout.write(self.style.SUCCESS(f"{action} site: {site.domain} (id={site.id})"))

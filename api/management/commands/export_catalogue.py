"""Write the public catalogue export for a release.

    python manage.py export_catalogue --version v0.11.0

writes three files to data/exports/:

    amrx-catalogue-<release>.json   header, then every public category, tool and resource
    amrx-tools-<release>.csv        one row per tool
    amrx-resources-<release>.csv    one row per resource

The export is built from the API's public querysets and serializers
(api/catalogue.py), so it matches what the API serves. See RELEASING.md for
when and where to run it.
"""
import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from api import catalogue

# A release such as v0.11.0, 0.11.0 or v1.0.0-rc.1; it becomes part of file names
RELEASE = re.compile(r"^v?\d+(?:\.\d+)*(?:-[0-9A-Za-z]+(?:\.[0-9A-Za-z]+)*)?$")


class Command(BaseCommand):
    help = "Write the public catalogue as JSON and CSV files for a release (see RELEASING.md)."

    def create_parser(self, prog_name, subcommand, **kwargs):
        # Django gives every command a --version option that prints Django's
        # version. "resolve" lets this command's --version <release> replace it.
        return super().create_parser(prog_name, subcommand, conflict_handler="resolve", **kwargs)

    def add_arguments(self, parser):
        parser.add_argument(
            "--version", required=True, dest="release", metavar="RELEASE",
            help="Release the export belongs to, such as v0.11.0. It is used in the file names.",
        )
        parser.add_argument(
            "--output-dir", default=str(Path(settings.BASE_DIR) / "data" / "exports"),
            help="Folder to write to (default: data/exports/).",
        )
        parser.add_argument(
            "--force", action="store_true",
            help="Overwrite files that already exist for this release.",
        )

    def handle(self, *args, release, output_dir, force, **options):
        if not RELEASE.match(release):
            raise CommandError(f"{release!r} is not a release number such as v0.11.0.")

        output = Path(output_dir)
        paths = {
            "json": output / f"amrx-catalogue-{release}.json",
            "tools": output / f"amrx-tools-{release}.csv",
            "resources": output / f"amrx-resources-{release}.csv",
        }
        existing = [path.name for path in paths.values() if path.exists()]
        if existing and not force:
            raise CommandError(
                f"Files for {release} already exist: {', '.join(existing)}. "
                "Published exports shouldn't change; use --force only if this release isn't published yet."
            )

        data = catalogue.build_catalogue(release)
        emails = catalogue.email_addresses(data)
        if emails:
            listed = "\n".join(f"  {section}/{slug}: {address}" for section, slug, address in emails)
            raise CommandError(
                "The export would contain email addresses. Remove them from these records, "
                f"then run the export again:\n{listed}"
            )

        output.mkdir(parents=True, exist_ok=True)
        files = {
            "json": catalogue.catalogue_json(data),
            "tools": catalogue.tools_csv(data["tools"]),
            "resources": catalogue.resources_csv(data["resources"]),
        }
        for key, text in files.items():
            # newline="" keeps the CSV rows' \r\n endings as the csv module wrote them
            paths[key].write_text(text, encoding="utf-8", newline="")

        counts = data["counts"]
        self.stdout.write(self.style.SUCCESS(
            f"Exported {counts['tools']} tools, {counts['resources']} resources and "
            f"{counts['categories']} categories for {release} (licence: {data['licence']})."
        ))
        for path in paths.values():
            self.stdout.write(f"  {path}")

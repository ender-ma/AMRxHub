"""Fill the slugs of existing resources and resource categories (step 2 of 3).

Clashes get -2, -3, ... in order of creation (lowest id keeps the plain slug).
A resource category also avoids every tool category slug, because both kinds
share /api/v1/categories/<slug>/; tool categories were filled first by
tools/0019. Reversing does nothing: 0008's reversal drops the columns.
"""
from django.db import migrations

from main.slugs import unique_slug


def fill_slugs(apps, schema_editor):
    ToolCategory = apps.get_model("tools", "ToolCategory")
    ResourceCategory = apps.get_model("resources", "ResourceCategory")
    ResourceItem = apps.get_model("resources", "ResourceItem")

    def category_taken(slug):
        return (
            ResourceCategory.objects.filter(slug=slug).exists()
            or ToolCategory.objects.filter(slug=slug).exists()
        )

    for category in ResourceCategory.objects.filter(slug="").order_by("pk"):
        category.slug = unique_slug(category.name, 120, category_taken, "category")
        category.save(update_fields=["slug"])

    for item in ResourceItem.objects.filter(slug="").order_by("pk"):
        item.slug = unique_slug(
            item.title, 220, lambda s: ResourceItem.objects.filter(slug=s).exists(), "resource"
        )
        item.save(update_fields=["slug"])


class Migration(migrations.Migration):

    dependencies = [
        ("resources", "0008_add_slugs"),
        ("tools", "0019_fill_slugs"),
    ]

    operations = [
        migrations.RunPython(fill_slugs, migrations.RunPython.noop),
    ]

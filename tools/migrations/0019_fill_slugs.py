"""Fill the slugs of existing tools and tool categories from their names (step 2 of 3).

Clashes get -2, -3, ... in order of creation (lowest id keeps the plain slug).
Resource categories are filled after this, by resources/0009, and avoid every
tool category slug, because both kinds share /api/v1/categories/<slug>/.
Reversing does nothing: 0018's reversal drops the columns.
"""
from django.db import migrations

from main.slugs import unique_slug


def fill_slugs(apps, schema_editor):
    ToolCategory = apps.get_model("tools", "ToolCategory")
    Tool = apps.get_model("tools", "Tool")

    for category in ToolCategory.objects.filter(slug="").order_by("pk"):
        category.slug = unique_slug(
            category.name, 120, lambda s: ToolCategory.objects.filter(slug=s).exists(), "category"
        )
        category.save(update_fields=["slug"])

    for tool in Tool.objects.filter(slug="").order_by("pk"):
        tool.slug = unique_slug(tool.name, 220, lambda s: Tool.objects.filter(slug=s).exists(), "tool")
        tool.save(update_fields=["slug"])


class Migration(migrations.Migration):

    dependencies = [
        ("tools", "0018_add_slugs"),
    ]

    operations = [
        migrations.RunPython(fill_slugs, migrations.RunPython.noop),
    ]

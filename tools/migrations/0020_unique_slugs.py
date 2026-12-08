"""Make tool and tool category slugs unique (step 3 of 3)."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("tools", "0019_fill_slugs"),
    ]

    operations = [
        migrations.AlterField(
            model_name="toolcategory",
            name="slug",
            field=models.SlugField(blank=True, help_text="Public identifier used by the API. Filled in from the name and never changed afterwards.", max_length=120, unique=True),
        ),
        migrations.AlterField(
            model_name="tool",
            name="slug",
            field=models.SlugField(blank=True, help_text="Public identifier used by the API. Filled in from the name and never changed afterwards.", max_length=220, unique=True),
        ),
    ]

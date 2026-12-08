"""Make resource and resource category slugs unique (step 3 of 3)."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("resources", "0009_fill_slugs"),
    ]

    operations = [
        migrations.AlterField(
            model_name="resourcecategory",
            name="slug",
            field=models.SlugField(blank=True, help_text="Public identifier used by the API. Filled in from the name and never changed afterwards.", max_length=120, unique=True),
        ),
        migrations.AlterField(
            model_name="resourceitem",
            name="slug",
            field=models.SlugField(blank=True, help_text="Public identifier used by the API. Filled in from the title and never changed afterwards.", max_length=220, unique=True),
        ),
    ]

"""Add slug columns to resources and resource categories (step 1 of 3).

The columns start empty and non-unique; 0009 fills them and 0010 makes them
unique. They are separate migrations because PostgreSQL won't alter a table
in the same transaction that updated its rows.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("resources", "0007_resourceclick"),
    ]

    operations = [
        migrations.AddField(
            model_name="resourcecategory",
            name="slug",
            field=models.SlugField(blank=True, default="", max_length=120, db_index=False),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="resourceitem",
            name="slug",
            field=models.SlugField(blank=True, default="", max_length=220, db_index=False),
            preserve_default=False,
        ),
    ]

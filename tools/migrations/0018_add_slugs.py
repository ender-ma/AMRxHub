"""Add slug columns to tools and tool categories (step 1 of 3).

The columns start empty and non-unique; 0019 fills them and 0020 makes them
unique. They are separate migrations because PostgreSQL won't alter a table
in the same transaction that updated its rows.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("tools", "0017_tool_sponsorship"),
    ]

    operations = [
        migrations.AddField(
            model_name="toolcategory",
            name="slug",
            field=models.SlugField(blank=True, default="", max_length=120, db_index=False),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="tool",
            name="slug",
            field=models.SlugField(blank=True, default="", max_length=220, db_index=False),
            preserve_default=False,
        ),
    ]

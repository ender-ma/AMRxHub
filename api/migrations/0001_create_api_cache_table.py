"""Create the public API's cache table (CACHES["api"], table amrx_api_cache).

It holds the API's throttle counters and cached responses. As with
main/0010, creating it here means every `migrate` guarantees the table, so the
deploy doesn't depend on a separate `createcachetable` step. createcachetable
skips tables that already exist, so this is safe to rerun. Reversing drops
only this table.
"""
from django.core.management import call_command
from django.db import migrations

TABLE = "amrx_api_cache"


def create_cache_table(apps, schema_editor):
    call_command("createcachetable", database=schema_editor.connection.alias, verbosity=0)


def drop_cache_table(apps, schema_editor):
    schema_editor.execute(f"DROP TABLE IF EXISTS {schema_editor.quote_name(TABLE)}")


class Migration(migrations.Migration):

    dependencies = [
        ("main", "0010_create_shared_cache_table"),
    ]

    operations = [
        migrations.RunPython(create_cache_table, drop_cache_table),
    ]

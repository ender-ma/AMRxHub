"""Create the shared database cache table (CACHES["shared"]).

Rate limits, the tool-flag cooldown and the anonymous click counters all use
it. It used to rely on a separate `createcachetable` deploy step, which was
easy to miss; running it here means every `migrate` guarantees the table.
createcachetable skips tables that already exist, so this is safe to rerun.
"""
from django.core.management import call_command
from django.db import migrations


def create_cache_table(apps, schema_editor):
    call_command("createcachetable", database=schema_editor.connection.alias, verbosity=0)


class Migration(migrations.Migration):

    dependencies = [
        ("main", "0009_advertisement_sponsor_name"),
    ]

    operations = [
        migrations.RunPython(create_cache_table, migrations.RunPython.noop),
    ]

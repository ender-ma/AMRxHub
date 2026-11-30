"""Wipe the IP address and account from old tool clicks before the fields are removed."""
from django.db import migrations


def clear_personal_data(apps, schema_editor):
    ToolClick = apps.get_model("tools", "ToolClick")
    ToolClick.objects.exclude(ip_address=None, user=None).update(ip_address=None, user=None)


class Migration(migrations.Migration):

    dependencies = [
        ("tools", "0013_toolclick_visitor_hash_alter_toolclick_ip_address_and_more"),
    ]

    operations = [
        migrations.RunPython(clear_personal_data, migrations.RunPython.noop),
    ]

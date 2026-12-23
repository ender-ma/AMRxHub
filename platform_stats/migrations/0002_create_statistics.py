from django.db import migrations

STATS = [
    # key, label, source, order
    ("views", "Page views", "uploads", 1),
    ("registrations", "Registered users", "database", 2),
    ("tools", "Tools", "database", 3),
    ("resources", "Resources", "database", 4),
    ("countries", "Countries", "uploads", 5),
]


def create(apps, schema_editor):
    PlatformStat = apps.get_model("platform_stats", "PlatformStat")
    for key, label, source, order in STATS:
        PlatformStat.objects.get_or_create(key=key, defaults={"label": label, "source": source, "order": order})


def remove(apps, schema_editor):
    apps.get_model("platform_stats", "PlatformStat").objects.filter(key__in=[s[0] for s in STATS]).delete()


class Migration(migrations.Migration):
    dependencies = [("platform_stats", "0001_initial")]

    operations = [migrations.RunPython(create, remove)]

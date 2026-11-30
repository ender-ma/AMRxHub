"""Delete stored Google OAuth tokens.

SOCIALACCOUNT_STORE_TOKENS is now False, so allauth no longer saves them and
the site never used them.
"""
from django.db import migrations


def delete_social_tokens(apps, schema_editor):
    SocialToken = apps.get_model("socialaccount", "SocialToken")
    SocialToken.objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ("authentication", "0003_customuser_email_verification_token"),
        ("socialaccount", "0006_alter_socialaccount_extra_data"),
    ]

    operations = [
        migrations.RunPython(delete_social_tokens, migrations.RunPython.noop),
    ]

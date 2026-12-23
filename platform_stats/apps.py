from django.apps import AppConfig


class PlatformStatsConfig(AppConfig):
    name = "platform_stats"
    verbose_name = "Platform statistics"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from . import signals  # noqa: F401  (clears the statistics cache on changes)

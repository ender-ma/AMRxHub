from django import template

from ..stats import footnotes, public_stats

register = template.Library()

ICONS = {"views": "fa-solid fa-eye", "registrations": "fa-solid fa-users", "tools": "fa-solid fa-toolbox",
         "resources": "fa-solid fa-book-open", "countries": "fa-solid fa-globe-africa"}


@register.inclusion_tag("platform_stats/stats.html")
def platform_stats():
    """The platform statistics with their labels: {% load platform_stats %}{% platform_stats %}"""
    stats = [{**stat, "icon": ICONS.get(stat["key"], "fa-solid fa-chart-column")} for stat in public_stats()]
    return {"stats": stats, "footnotes": footnotes(stats)}

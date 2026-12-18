from django import template
from django.urls import reverse

from tools.models import Tool

from ..antispam import started_token
from ..flags import open_flag_exists
from ..forms import FlagForm

register = template.Library()


def dialog_context(context):
    return {
        "request": context["request"],
        "user": context["request"].user,
        "csrf_token": context.get("csrf_token"),
        "form": FlagForm(initial={"started": started_token()}),
    }


@register.inclusion_tag("feedback/flag_button.html", takes_context=True)
def flag_button(context, listing):
    """The floating Flag button for a tool or resource detail page, with its modal."""
    kind = "tool" if isinstance(listing, Tool) else "resource"
    user = context["request"].user
    return {
        **dialog_context(context),
        "flag_url": reverse("feedback:flag_listing", args=[kind, listing.pk]),
        "listing_name": listing.name if kind == "tool" else listing.title,
        "already_flagged": user.is_authenticated and open_flag_exists(user, listing),
    }


@register.inclusion_tag("feedback/flag_dialog.html", takes_context=True)
def flag_dialog(context):
    """The flag modal alone, for pages whose own links (class js-flag-open) open it."""
    return dialog_context(context)

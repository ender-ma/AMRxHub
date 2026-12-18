"""Receiving a flag: the checks, saving it and emailing TOOL_FLAG_EMAIL.

Used by the flag form page and modal (feedback.views.flag_listing) and by the
original JSON endpoint (tools.views.flag_tool), so both behave the same.
"""
import logging
from dataclasses import dataclass, field

from django.conf import settings
from django.core.cache import caches
from django.db import IntegrityError, transaction
from django.urls import reverse

from main import ratelimit
from main.mail import send_email_later
from resources.models import ResourceItem
from tools.models import Tool

from .antispam import spam_problem
from .forms import FlagForm
from .models import ListingFlag

logger = logging.getLogger(__name__)

HOURLY_LIMIT = (5, 60 * 60)  # flags per user, and per IP address
COOLDOWN_SECONDS = 30  # between two flags from one user, as before

THANKS = "Thank you. We've received your flag and a curator will look at it."
ALREADY = "You've already flagged this listing. Thank you."
TOO_MANY = "You've sent several flags in the last hour. Please try again later."
COOLDOWN = "Please wait 30 seconds before sending another flag."
LOOKS_AUTOMATED = "We couldn't send your flag. Please wait a few seconds and try again."
FIX_ERRORS = "Please check the form."


@dataclass
class Outcome:
    status: int
    message: str
    form: FlagForm = None
    flag: ListingFlag = None
    errors: dict = field(default_factory=dict)

    @property
    def ok(self):
        return self.status == 200

    def as_json(self):
        return {"success": self.ok, "message": self.message, "errors": self.errors}


def public_listing(kind, pk):
    """The approved, active tool or resource, or None."""
    model = {"tool": Tool, "resource": ResourceItem}.get(kind)
    return model.public.filter(pk=pk).first() if model and pk else None


def listing_kwargs(listing):
    return {"tool": listing} if isinstance(listing, Tool) else {"resource": listing}


def open_flag_exists(user, listing):
    return ListingFlag.objects.filter(user=user, status=ListingFlag.Status.OPEN, **listing_kwargs(listing)).exists()


def detail_url(listing):
    if isinstance(listing, Tool):
        return reverse("tools:tool_detail", args=[listing.pk])
    return reverse("resources:resource_detail", args=[listing.pk])


def submit_flag(request, listing, data):
    form = FlagForm(data)
    if spam_problem(data):
        logger.info("Flag rejected by spam checks (%s)", spam_problem(data))
        return Outcome(400, LOOKS_AUTOMATED, form)
    if not form.is_valid():
        errors = {name: [str(e) for e in errs] for name, errs in form.errors.items()}
        message = errors.get("reason", [FIX_ERRORS])[0]
        return Outcome(400, message, form, errors=errors)
    user = request.user
    if open_flag_exists(user, listing):
        return Outcome(409, ALREADY, form)
    cooldown_key = f"tool-flag-cooldown:{user.pk}"
    if caches["shared"].get(cooldown_key):
        return Outcome(429, COOLDOWN, form)
    if not (ratelimit.allow("flag-user", user.pk, *HOURLY_LIMIT)
            and ratelimit.allow_real_ip(request, "flag-ip", *HOURLY_LIMIT)):
        return Outcome(429, TOO_MANY, form)

    try:
        with transaction.atomic():
            flag = ListingFlag.objects.create(
                user=user, reason=form.cleaned_data["reason"], comment=form.cleaned_data["comment"].strip(),
                **listing_kwargs(listing),
            )
    except IntegrityError:  # a second request for the same listing got in first
        return Outcome(409, ALREADY, form)
    caches["shared"].set(cooldown_key, True, timeout=COOLDOWN_SECONDS)
    notify_staff(flag, user)
    return Outcome(200, THANKS, form, flag)


def notify_staff(flag, user):
    """Email TOOL_FLAG_EMAIL, as the flag feature always has. The reporter's
    email address goes only to staff (Terms of Use, section 6)."""
    if not settings.TOOL_FLAG_EMAIL:
        return
    listing = flag.listing
    if flag.tool_id:
        subject = f"Tool flagged: {listing.name}"
        details = (
            f"Tool: {listing.name}\n"
            f"Tool URL: {listing.url}\n"
            f"Tool ID: {listing.id}\n"
            f"Tool Category: {listing.category.name}\n"
            f"Tool Created: {listing.created_at}\n"
            f"Tool Last Updated: {listing.updated_at}\n"
            f"Tool Creator: {listing.added_by or 'Unknown'}\n"
        )
    else:
        subject = f"Resource flagged: {listing.title}"
        details = (
            f"Resource: {listing.title}\n"
            f"Resource link: {listing.link or 'None'}\n"
            f"Resource ID: {listing.id}\n"
            f"Resource Category: {listing.category.name}\n"
        )
    admin_link = settings.SITE_BASE_URL + reverse("admin:feedback_listingflag_change", args=[flag.pk])
    send_email_later(
        subject,
        (
            f"{details}"
            f"Page: {settings.SITE_BASE_URL}{detail_url(listing)}\n"
            f"Flagged by: {user.email}\n\n"
            f"Reason: {flag.get_reason_display()}\n\n"
            f"Comment:\n{flag.comment or '(none)'}\n\n"
            f"Resolve it in the admin: {admin_link}\n"
        ),
        [settings.TOOL_FLAG_EMAIL],
        label="tool flag",
    )

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from .antispam import started_token
from .flags import detail_url, open_flag_exists, public_listing, submit_flag
from .forms import FlagForm


def wants_json(request):
    return "application/json" in request.headers.get("Accept", "")


@login_required
@require_http_methods(["GET", "POST"])
def flag_listing(request, kind, pk):
    """The flag form. The Flag button opens it in a modal and posts here with
    fetch (JSON reply); without JavaScript the button links to this page."""
    listing = public_listing(kind, pk)
    if listing is None:
        raise Http404("No such listing.")

    if request.method == "POST":
        outcome = submit_flag(request, listing, request.POST)
        if wants_json(request):
            return JsonResponse(outcome.as_json(), status=outcome.status)
        if outcome.ok or outcome.status == 409:
            (messages.success if outcome.ok else messages.info)(request, outcome.message)
            return redirect(detail_url(listing))
        form, error = outcome.form, outcome.message
        status = outcome.status
    else:
        form, error, status = FlagForm(initial={"started": started_token()}), "", 200

    if form.is_bound:  # keep what they typed, with a fresh token for the next try
        form.data = {**form.data, "started": started_token(), "website": ""}
    return render(request, "feedback/flag_page.html", {
        "listing": listing,
        "kind": kind,
        "form": form,
        "error": error,
        "already_flagged": open_flag_exists(request.user, listing),
        "back_url": detail_url(listing),
    }, status=status)

from django import forms

from .antispam import HONEYPOT_FIELD, STARTED_FIELD
from .models import ListingFlag

Reason = ListingFlag.Reason


class FlagForm(forms.Form):
    reason = forms.ChoiceField(
        label="What's wrong?", choices=Reason.choices, widget=forms.RadioSelect,
        error_messages={"required": "Please choose a reason."},
    )
    comment = forms.CharField(
        label="Comment (optional)", required=False, max_length=1000,
        widget=forms.Textarea(attrs={"rows": 4, "maxlength": 1000}),
        help_text="Tell us what you noticed. Up to 1,000 characters.",
    )
    # Spam checks (see antispam.py). The honeypot is hidden from people.
    website = forms.CharField(
        required=False, label="Leave this empty",
        widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"}),
    )
    started = forms.CharField(required=False, widget=forms.HiddenInput)

    def __init__(self, data=None, *args, **kwargs):
        super().__init__(normalise_reason(data) if data is not None else None, *args, **kwargs)


def normalise_reason(data):
    """Accept the reason as a code, as its label, or (from the original flag
    endpoint) as free text, which is kept as the comment with reason Other."""
    data = {key: data.get(key, "") for key in ("reason", "comment", HONEYPOT_FIELD, STARTED_FIELD)}
    reason = str(data["reason"] or "").strip()
    if reason and reason not in Reason.values:
        by_label = {label.lower(): value for value, label in Reason.choices}
        if reason.lower() in by_label:
            reason = by_label[reason.lower()]
        else:
            data["comment"] = str(data["comment"] or "").strip() or reason
            reason = Reason.OTHER
    data["reason"] = reason
    return data

from django import forms

from resources.models import ResourceCategory

from .decisions import D, outcomes_for


class DecisionForm(forms.Form):
    """Step 1 of the Decide page: the outcome and what its wording needs."""

    outcome = forms.ChoiceField(label="Outcome", widget=forms.RadioSelect)
    resource_category = forms.ModelChoiceField(
        label="Resource category (A2)", queryset=ResourceCategory.public.order_by("name"), required=False,
        help_text="Where the new resource is listed.",
    )
    duplicate_link = forms.URLField(
        label="Link to the existing listing (R1)", required=False, assume_scheme="https",
    )
    missing_details = forms.CharField(
        label="What's missing (R8)", required=False, widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Goes into the email, for example 'the current version and the licence'.",
    )
    expected_status = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, submission, **kwargs):
        super().__init__(*args, **kwargs)
        self.submission = submission
        self.fields["outcome"].choices = outcomes_for(submission)

    def clean(self):
        cleaned = super().clean()
        code = cleaned.get("outcome")
        if code == D.A2 and not cleaned.get("resource_category"):
            self.add_error("resource_category", "Choose the resource category for A2.")
        if code == D.R1 and not cleaned.get("duplicate_link"):
            self.add_error("duplicate_link", "Give the link to the existing listing for R1.")
        if code == D.R8 and not (cleaned.get("missing_details") or "").strip():
            self.add_error("missing_details", "Say what's missing for R8.")
        return cleaned


class EmailForm(forms.Form):
    """Step 2: the email, prefilled from the standard wording and editable."""

    subject = forms.CharField(max_length=200)
    body = forms.CharField(label="Message", widget=forms.Textarea(attrs={"rows": 16, "cols": 90}))

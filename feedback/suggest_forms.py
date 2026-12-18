"""The "Suggest a tool or resource" forms.

ModelForms on the real Tool and ResourceItem, with an explicit list of the
descriptive fields only, so labels, choices and limits match the admin and no
admin-only field (approval status, featured, active, files...) can be posted.
The workflow fields (relationship, notes, credit, confirmations) are extra
form fields saved on the Submission.
"""
from django import forms
from django.urls import reverse

from resources.models import ResourceCategory, ResourceItem
from tools.models import Tool, ToolCategory

from .duplicates import find_duplicates
from .models import Submission

TOOL_FIELDS = [
    "name", "short_description", "description", "category", "url", "tool_type",
    "institution", "version", "author", "license", "features", "requirements",
]
TOOL_REQUIRED = {"name", "short_description", "description", "category", "url", "institution", "version",
                 "author", "license"}
RESOURCE_FIELDS = ["category", "title", "description", "link", "link_text"]
RESOURCE_REQUIRED = {"category", "title", "description", "link"}  # link_text defaults to "Visit <title>"
WORKFLOW_FIELDS = ["relationship", "reviewer_notes", "credit_wanted", "credit_name",
                   "confirm_criteria", "confirm_rights", "not_duplicate"]


class SuggestionFormMixin(forms.Form):
    """Workflow fields and checks shared by both forms."""

    relationship = forms.ChoiceField(
        label="Your connection to it", choices=Submission.Relationship.choices, widget=forms.RadioSelect,
        error_messages={"required": "Please tell us your connection to it."},
    )
    reviewer_notes = forms.CharField(
        label="Notes for reviewers (optional)", required=False, max_length=2000,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Anything that helps us review it. Not shown on the site.",
    )
    credit_wanted = forms.BooleanField(
        label="Show 'Suggested by' with my name", required=False,
        help_text="If we list it, the page will say who suggested it. You can remove this at any time.",
    )
    credit_name = forms.CharField(
        label="Name to show", required=False, max_length=100,
        help_text="As it should appear, for example your full name. Never your email address.",
    )
    confirm_criteria = forms.BooleanField(
        label="I have read the inclusion criteria",
        error_messages={"required": "Please confirm that you have read the inclusion criteria."},
    )
    confirm_rights = forms.BooleanField(
        label="I have the right to share this text, and AMRx Hub may edit and publish it.",
        error_messages={"required": "Please confirm that you may share this text."},
    )
    not_duplicate = forms.BooleanField(label="Mine is different", required=False)
    # Spam checks (feedback/antispam.py); people never see the honeypot
    website = forms.CharField(
        required=False, label="Leave this empty",
        widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"}),
    )
    started = forms.CharField(required=False, widget=forms.HiddenInput)

    name_field = url_field = None  # set by each form
    duplicates = ()

    def __init__(self, *args, editing=None, **kwargs):
        self.editing = editing  # the record being edited, excluded from the duplicate check
        super().__init__(*args, **kwargs)
        for name in self.required_fields:
            self.fields[name].required = True
        for name, text in self.help_texts.items():
            self.fields[name].help_text = text

    def clean(self):
        cleaned = super().clean()
        url = cleaned.get(self.url_field)
        if url and not url.lower().startswith(("http://", "https://")):
            self.add_error(self.url_field, "The link must start with http:// or https://.")
        credit_name = (cleaned.get("credit_name") or "").strip()
        if cleaned.get("credit_wanted") and not credit_name:
            self.add_error("credit_name", "Please enter the name to show, or untick the box.")
        elif "@" in credit_name:
            self.add_error("credit_name", "Please enter a name, not an email address.")
        self.duplicates = find_duplicates(cleaned.get(self.name_field), url, exclude=self.editing)
        if self.duplicates and not cleaned.get("not_duplicate"):
            self.add_error("not_duplicate", "This looks like it's already on AMRx Hub. If yours is different, "
                                            "tick 'Mine is different' to continue.")
        return cleaned

    def workflow_data(self):
        return {name: self.cleaned_data.get(name) for name in ("relationship", "reviewer_notes",
                                                                "credit_wanted", "credit_name")}


def grouped_tool_categories():
    categories = list(ToolCategory.public.order_by("order", "name"))
    groups = [
        ("Organism-specific", [(c.pk, c.name) for c in categories if c.category_type == "organism"]),
        ("General use", [(c.pk, c.name) for c in categories if c.category_type == "general"]),
    ]
    return [("", "Choose a category")] + [group for group in groups if group[1]]


class ToolSuggestionForm(SuggestionFormMixin, forms.ModelForm):
    name_field, url_field = "name", "url"
    required_fields = TOOL_REQUIRED
    help_texts = {
        "name": "The tool's name, as its developers write it.",
        "short_description": "One or two sentences on what it does. Up to 300 characters.",
        "description": "What the tool does, what you put in and what you get back.",
        "category": "The organism it targets, or the kind of analysis for general-use tools. "
                    "Reviewers may move it.",
        "url": "The address where people use the tool, starting with https://.",
        "tool_type": "How people use it.",
        "institution": "The organisation that develops or hosts it.",
        "version": "The current version, for example 2.1 or 'web version'.",
        "author": "The developers or the publication's authors.",
        "license": "For example MIT, GPL-3.0, CC BY 4.0, or 'free to use'.",
        "features": "Optional. Key features, one per line.",
        "requirements": "Optional. Anything people need, such as a free account or a file format.",
    }

    class Meta:
        model = Tool
        fields = TOOL_FIELDS
        labels = {"author": "Authors", "license": "Licence", "description": "Detailed description",
                  "url": "URL", "short_description": "Short description"}
        widgets = {
            "description": forms.Textarea(attrs={"rows": 6}),
            "features": forms.Textarea(attrs={"rows": 4}),
            "requirements": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        category = self.fields["category"]
        category.queryset = ToolCategory.public.all()
        category.choices = grouped_tool_categories()


class ResourceSuggestionForm(SuggestionFormMixin, forms.ModelForm):
    name_field, url_field = "title", "link"
    required_fields = RESOURCE_REQUIRED
    help_texts = {
        "category": "The focus area it fits best.",
        "title": "The resource's title.",
        "description": "What it is, who it's for and how it supports AMR research, education or practice.",
        "link": "Where people can open it, starting with https://.",
        "link_text": "The text of the button on its page. Leave it as it is if you're not sure.",
    }

    class Meta:
        model = ResourceItem
        fields = RESOURCE_FIELDS
        labels = {"link_text": "Link text"}
        widgets = {"description": forms.Textarea(attrs={"rows": 6})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = ResourceCategory.public.order_by("name")
        self.fields["category"].empty_label = "Choose a category"

    def clean(self):
        cleaned = super().clean()
        if not (cleaned.get("link_text") or "").strip() and cleaned.get("title"):
            cleaned["link_text"] = f"Visit {cleaned['title']}"[:100]
            self.instance.link_text = cleaned["link_text"]
        return cleaned


FORMS = {"tool": ToolSuggestionForm, "resource": ResourceSuggestionForm}
CRITERIA_URL_NAME = "curation_policy"


def criteria_url():
    return reverse(CRITERIA_URL_NAME) + "#what-we-list"

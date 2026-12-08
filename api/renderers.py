from rest_framework.renderers import BrowsableAPIRenderer


class PublicBrowsableAPIRenderer(BrowsableAPIRenderer):
    """The browsable API, without a CSRF token in the page.

    API pages are cached and served to everyone (cache_page). DRF's template
    embeds the visitor's CSRF token, so a cached page would hand one visitor's
    token to the next. The API is read-only and has no forms, so it needs no
    token. Leaving it out also means the page never sets a CSRF cookie.
    """

    def get_context(self, data, accepted_media_type, renderer_context):
        context = super().get_context(data, accepted_media_type, renderer_context)
        context["csrf_token"] = ""
        return context

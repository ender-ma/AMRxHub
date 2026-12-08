from rest_framework.pagination import PageNumberPagination


class APIPagination(PageNumberPagination):
    """?page=N, 25 records per page by default; ?page_size= up to 100."""

    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100

    def get_paginated_response_schema(self, schema):
        response = super().get_paginated_response_schema(schema)
        example = "https://amrxhub.helixbiogeninstitute.org/api/v1/tools/?page={}"
        properties = response["properties"]
        properties["count"]["description"] = "Number of records across all pages."
        properties["next"]["example"] = example.format(3)
        properties["next"]["description"] = "URL of the next page, or null on the last page."
        properties["previous"]["example"] = example.format(1)
        properties["previous"]["description"] = "URL of the previous page, or null on the first page."
        return response

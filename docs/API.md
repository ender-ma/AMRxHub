# AMRx Hub API

The AMRx Hub API gives read-only access to the AMRx Hub catalogue of
antimicrobial resistance (AMR) tools and resources: the same approved records
you see on the website, as JSON, for use in scripts, pipelines and other
services.

- **Base URL:** `https://amrxhub.helixbiogeninstitute.org/api/v1/`
- **No key or account is needed.** Every request is anonymous.
- **Read-only.** Only `GET` (and `OPTIONS`) requests are accepted.
- **Interactive documentation:** [Swagger UI](https://amrxhub.helixbiogeninstitute.org/api/v1/docs/)
  and [ReDoc](https://amrxhub.helixbiogeninstitute.org/api/v1/redoc/).
- **OpenAPI schema:** [`/api/v1/schema/`](https://amrxhub.helixbiogeninstitute.org/api/v1/schema/)
  (YAML; add `?format=json` for JSON). The same schema is in
  [`openapi.yaml`](../openapi.yaml) at the root of this repository.

Only records that have been reviewed and approved, and that sit in an active
category, are served. Records awaiting review, rejected or withdrawn never
appear, and asking for one by its slug returns `404`.

## Endpoints

| Endpoint | What it returns |
|---|---|
| `GET /api/v1/tools/` | Tools, 25 per page |
| `GET /api/v1/tools/<slug>/` | One tool |
| `GET /api/v1/resources/` | Resources (guides, reports, datasets and similar), 25 per page |
| `GET /api/v1/resources/<slug>/` | One resource |
| `GET /api/v1/categories/` | Tool and resource categories |
| `GET /api/v1/categories/<slug>/` | One category |
| `GET /api/v1/organisms/` | Organism-specific tool categories only |
| `GET /api/v1/export/latest.json` | The whole catalogue in one JSON document (see [Bulk export](#bulk-export)) |
| `GET /api/v1/export/latest.csv` | Every tool as CSV |

Records are identified by a **slug** such as `tb-profiler` or
`klebsiella-pneumoniae`. Slugs never change, even when a record is renamed, so
they are safe to store. A tool category and a resource category never share a
slug.

Each tool and resource includes its category (`slug`, `name`, `kind` and
`category_type`) and `page_url`, the address of its page on AMRx Hub. A tool's
`licence` is the tool's own software licence; it is not the licence of the
AMRx Hub metadata (see [below](#licence-for-the-metadata)). `suggested_by_name`
is the name of the person who suggested a listing, only if they agreed to be
credited; otherwise it is an empty string. Every field is
described in the [interactive documentation](https://amrxhub.helixbiogeninstitute.org/api/v1/docs/).

Categories have a `kind` of `"tool"` or `"resource"`. Tool categories also
have a `category_type`: `"organism"` for organism-specific categories (such as
*Klebsiella pneumoniae*) or `"general"` for general-use ones (such as AMR gene
detection). For resource categories it is `null`.

## Filters and search

| Parameter | Endpoint | Meaning |
|---|---|---|
| `organism` | tools | Slug of an organism-specific category, from `/api/v1/organisms/`. A general-use category slug returns no tools. |
| `category` | tools, resources | Slug of a category of the matching kind, from `/api/v1/categories/`. |
| `tool_type` | tools | One of `web`, `download`, `api`, `database`, `standalone`. Any other value returns `400`. |
| `search` | tools, resources | Words to look for, case-insensitively, in a tool's name, short description and description, or a resource's title and description. Every word must match somewhere. |

Parameters combine, for example
`/api/v1/tools/?organism=klebsiella-pneumoniae&tool_type=web`.

## Pagination

List responses look like this:

```json
{
  "count": 123,
  "next": "https://amrxhub.helixbiogeninstitute.org/api/v1/tools/?page=2",
  "previous": null,
  "results": [ ... ]
}
```

- `page` chooses the page, starting at 1.
- `page_size` sets the number of records per page: 25 by default, at most 100.
  Larger values are reduced to 100.
- Follow `next` until it is `null` to fetch every record. Records are in
  alphabetical order of name (or title), so pages don't overlap.

## Rate limits and caching

Each IP address may make up to **60 requests a minute** and **5,000 requests a
day**. These are the defaults; the limits in force may differ. Past either
limit the API replies `429 Too Many Requests` with a `Retry-After` header
giving the number of seconds to wait. The examples below wait and try again.

Responses are cached for up to 10 minutes, so a change made on AMRx Hub can
take that long to appear in the API.

If you need the whole catalogue, page through with `page_size=100` (a few
requests) rather than fetching records one at a time.

The API sends CORS headers, so web pages on any site can call it from the
browser. No cookies or credentials are used.

## Bulk export

To get the whole catalogue in one request, use the export:

- [`/api/v1/export/latest.json`](https://amrxhub.helixbiogeninstitute.org/api/v1/export/latest.json):
  a header (`release`, `generated_at` in UTC, `licence`, `api_version` and
  record `counts`), then every public category, tool and resource, each sorted
  by slug. Records have the same fields as in the rest of the API.
- [`/api/v1/export/latest.csv`](https://amrxhub.helixbiogeninstitute.org/api/v1/export/latest.csv):
  every public tool as CSV (UTF-8), one row per tool. The category becomes
  `category_slug`, `category_name`, `category_kind` and `category_type`, and
  lists such as `features` are joined with `; `.

Both are built from the live catalogue, cached for up to an hour, and subject
to the same rate limits as the rest of the API.

For a fixed snapshot to cite, use a release: every AMRx Hub release includes
`amrx-catalogue-<release>.json`, `amrx-tools-<release>.csv` and
`amrx-resources-<release>.csv` in [`data/exports/`](../data/exports/) of this
repository, and the release is archived on Zenodo with its own DOI.

## Examples

The examples use `tb-profiler` as the slug of one tool. Any slug from a list
response works.

### curl

The paging example uses [jq](https://jqlang.org/) to read the JSON.

```sh
# 1. List all Klebsiella pneumoniae tools (100 fit on one page)
curl "https://amrxhub.helixbiogeninstitute.org/api/v1/tools/?organism=klebsiella-pneumoniae&page_size=100"

# 2. Page through every tool, printing each name
url="https://amrxhub.helixbiogeninstitute.org/api/v1/tools/?page_size=100"
while [ "$url" != "null" ]; do
  page=$(curl --silent --fail --retry 5 "$url") || break
  echo "$page" | jq -r '.results[].name'
  url=$(echo "$page" | jq -r '.next')
done

# 3. Fetch one tool by its slug
curl "https://amrxhub.helixbiogeninstitute.org/api/v1/tools/tb-profiler/"
```

`curl --retry` waits for the time given in `Retry-After` before retrying a
`429` response.

### Python (requests)

```python
import time

import requests

BASE = "https://amrxhub.helixbiogeninstitute.org/api/v1"


def get(url, params=None):
    """GET a URL, waiting and retrying if the rate limit is reached."""
    while True:
        response = requests.get(url, params=params, timeout=30)
        if response.status_code == 429:
            time.sleep(int(response.headers.get("Retry-After", "60")))
            continue
        response.raise_for_status()
        return response.json()


def get_all(url, params=None):
    """Every record from a list endpoint, following `next` page by page."""
    records = []
    while url:
        page = get(url, params)
        records.extend(page["results"])
        url, params = page["next"], None  # `next` already holds the parameters
    return records


# 1. List all Klebsiella pneumoniae tools
kleb_tools = get_all(f"{BASE}/tools/", {"organism": "klebsiella-pneumoniae", "page_size": 100})
for tool in kleb_tools:
    print(tool["name"], tool["url"])

# 2. Page through every tool
all_tools = get_all(f"{BASE}/tools/", {"page_size": 100})
print(len(all_tools), "tools")

# 3. Fetch one tool by its slug
tool = get(f"{BASE}/tools/tb-profiler/")
print(tool["name"], "-", tool["short_description"])
```

### R (httr2)

```r
library(httr2)

base <- "https://amrxhub.helixbiogeninstitute.org/api/v1"

# GET a URL as parsed JSON; req_retry() waits for Retry-After on a 429
get_json <- function(url) {
  request(url) |>
    req_retry(max_tries = 5) |>
    req_perform() |>
    resp_body_json()
}

# Every record from a list endpoint, following `next` page by page
get_all <- function(url) {
  records <- list()
  while (!is.null(url)) {
    page <- get_json(url)
    records <- c(records, page$results)
    url <- page$`next`
  }
  records
}

# 1. List all Klebsiella pneumoniae tools
kleb_tools <- get_all(paste0(base, "/tools/?organism=klebsiella-pneumoniae&page_size=100"))
vapply(kleb_tools, \(tool) tool$name, character(1))

# 2. Page through every tool, as a data frame of slug, name and type
all_tools <- get_all(paste0(base, "/tools/?page_size=100"))
tools_df <- do.call(rbind, lapply(all_tools, \(tool) data.frame(
  slug = tool$slug, name = tool$name, tool_type = tool$tool_type
)))
nrow(tools_df)

# 3. Fetch one tool by its slug
tool <- get_json(paste0(base, "/tools/tb-profiler/"))
tool$name
```

## Errors

| Status | Meaning |
|---|---|
| `400` | A filter value isn't allowed, such as an unknown `tool_type`. The body names the parameter. |
| `404` | No public record has that slug. |
| `405` | Anything other than `GET` or `OPTIONS`. |
| `429` | Rate limit reached. Wait for the number of seconds in `Retry-After`. |

Error bodies are JSON, for example `{"detail": "Not found."}`.

## Licence for the metadata

Current licence: To be confirmed

The licence for the catalogue metadata (the names, descriptions, categories
and other details served by this API and the bulk export) has not been
decided yet. This section will be updated when it is. The tools and resources
themselves belong to their own authors and keep their own licences.

The AMRx Hub source code is licensed separately, under the Apache License 2.0
(see [`LICENSE`](../LICENSE)).

<!-- The "Current licence" line above must match METADATA_LICENCE in
main/settings.py; api/tests_schema.py checks this. -->

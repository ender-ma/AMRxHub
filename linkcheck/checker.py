"""Checks URLs and decides each result. No database access and no Django models.

The rules are explained for curators in docs/LINK_CHECKER.md; keep the two in
step. Anything that isn't clear evidence of a dead link is `unsure`.
"""
import html
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from urllib.parse import urldefrag, urlsplit

import requests
from django.conf import settings
from requests.adapters import HTTPAdapter
from urllib3.exceptions import HTTPError, NameResolutionError

WORKS, BROKEN, UNSURE, MOVED, NOT_CHECKED = "works", "broken", "unsure", "moved", "not_checked"

MAX_REDIRECTS = 5
MAX_BODY_BYTES = 64 * 1024
# HEAD statuses that GET must confirm, because some servers handle HEAD badly
CONFIRM_WITH_GET = {403, 404, 405}
PERMANENT_REDIRECTS = {301, 308}
# The server left out an intermediate certificate. Browsers can usually fetch it; Python can't.
INCOMPLETE_CHAIN = {"unable to get local issuer certificate", "unable to verify the first certificate"}
TITLE = re.compile(r"<title[^>]*>(.*?)</title", re.IGNORECASE | re.DOTALL)
NOT_FOUND_TITLE = re.compile(r"404|not found", re.IGNORECASE)  # also matches "page not found"


@dataclass(frozen=True)
class Config:
    user_agent: str
    connect_timeout: float
    read_timeout: float
    workers: int
    host_delay: float
    retry_delay: float

    @classmethod
    def from_settings(cls):
        return cls(
            user_agent=settings.LINK_CHECK_USER_AGENT,
            connect_timeout=settings.LINK_CHECK_CONNECT_TIMEOUT,
            read_timeout=settings.LINK_CHECK_READ_TIMEOUT,
            workers=settings.LINK_CHECK_WORKERS,
            host_delay=settings.LINK_CHECK_HOST_DELAY,
            retry_delay=settings.LINK_CHECK_RETRY_DELAY,
        )


@dataclass(frozen=True)
class Outcome:
    result: str
    reason: str
    status_code: int | None = None
    response_ms: int | None = None
    method: str = ""
    attempts: int = 0
    final_url: str = ""
    checked_at: datetime | None = None


def silent(message):
    pass


# --- URLs --------------------------------------------------------------------

def normalise(url):
    """Trim whitespace and drop the #fragment, which is never sent to a server."""
    url = (url or "").strip()
    try:
        return urldefrag(url).url
    except ValueError:
        return url


def why_not_checkable(url):
    """Why a normalised URL can't be requested, or "" if it can."""
    if not url:
        return "No external link"
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return "Not a valid web address"
    if parts.scheme.lower() not in {"http", "https"}:
        return "Not an http or https link"
    return "" if host else "Not a valid web address"


def site(url):
    """Host name without "www.", so example.org and www.example.org are one site."""
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def group_by_host(urls):
    """Lists of URLs, one list per site. Lists may run in parallel; the URLs
    within a list must not."""
    groups = {}
    for url in urls:
        groups.setdefault(site(url), []).append(url)
    return list(groups.values())


# --- One URL -----------------------------------------------------------------

def make_session(config):
    session = requests.Session()
    session.max_redirects = MAX_REDIRECTS
    session.headers.update({
        "User-Agent": config.user_agent,
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
    })
    adapter = HTTPAdapter(pool_maxsize=config.workers)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def is_html(response):
    content_type = response.headers.get("Content-Type", "").lower()
    return not content_type or "html" in content_type


def read_title(response, time_limit):
    """The page's <title>, reading at most MAX_BODY_BYTES within `time_limit` seconds."""
    body, deadline = b"", time.monotonic() + time_limit
    try:
        for chunk in response.iter_content(8192):
            body += chunk
            if len(body) >= MAX_BODY_BYTES or time.monotonic() > deadline:
                break
    except (requests.RequestException, HTTPError):
        pass  # the server did answer; judge it on its status and what arrived
    body = body[:MAX_BODY_BYTES]
    try:
        text = body.decode(response.encoding or "utf-8", errors="replace")
    except LookupError:  # the server named an encoding that doesn't exist
        text = body.decode("utf-8", errors="replace")
    match = TITLE.search(text)
    # PostgreSQL can't store NUL characters, which malformed pages can contain
    return " ".join(html.unescape(match.group(1)).replace("\x00", "").split()) if match else ""


def judge_response(url, response, title=""):
    """(result, reason) for a final response."""
    status = response.status_code
    if status in {404, 410} or 500 <= status <= 599:
        return BROKEN, str(status)
    if status in {401, 403, 429}:
        return UNSURE, f"{status}: the site refused the checker"
    if not 200 <= status <= 299:
        return UNSURE, f"{status}: unexpected status"
    if NOT_FOUND_TITLE.search(title):
        return UNSURE, f'Page title suggests it is missing: "{title[:150]}"'
    if urlsplit(url).path not in {"", "/"} and urlsplit(response.url).path in {"", "/"}:
        return UNSURE, "Redirected to a home page"
    if site(response.url) != site(url) and any(r.status_code in PERMANENT_REDIRECTS for r in response.history):
        return MOVED, "Permanently moved to another site"
    return WORKS, str(status)


def judge_error(error):
    """(result, reason) when there was no final response."""
    # Order matters: ConnectTimeout and SSLError are also ConnectionErrors
    if isinstance(error, requests.Timeout):
        return BROKEN, "timeout"
    if isinstance(error, requests.exceptions.SSLError):
        # Say which: an expired certificate and an incomplete chain look the same otherwise
        detail = re.search(r"certificate verify failed: (.+?) \(_ssl", str(error))
        detail = detail.group(1)[:150] if detail else ""
        if detail in INCOMPLETE_CHAIN:
            return UNSURE, f"Certificate could not be verified, but browsers may accept it ({detail})"
        return BROKEN, "SSL/certificate error" + (f" ({detail})" if detail else "")
    if isinstance(error, requests.TooManyRedirects):
        return UNSURE, f"More than {MAX_REDIRECTS} redirects"
    if isinstance(error, requests.ConnectionError):
        cause = getattr(error.args[0], "reason", error.args[0]) if error.args else error
        if isinstance(cause, NameResolutionError):
            return BROKEN, "unknown domain"
        if isinstance(cause, ConnectionRefusedError) or "refused" in str(cause).lower():
            return BROKEN, "connection refused"
    # Dropped connections, invalid redirects and so on: often bot protection
    return UNSURE, f"Could not check: {type(error).__name__}"


def request_once(session, method, url, config, log):
    """One HEAD or GET, following redirects. Returns (Outcome, needs_get)."""
    started = time.perf_counter()
    details = {"method": method, "checked_at": datetime.now(timezone.utc)}
    try:
        response = session.request(
            method, url, allow_redirects=True, stream=True,
            timeout=(config.connect_timeout, config.read_timeout),
        )
    except (requests.RequestException, HTTPError, UnicodeError) as error:
        # requests lets a few urllib3 and encoding errors through for odd addresses
        elapsed = round((time.perf_counter() - started) * 1000)
        result, reason = judge_error(error)
        log(f"{method} {url}: {reason}")
        return Outcome(result, reason, response_ms=elapsed, **details), method == "HEAD"

    with response:
        elapsed = round((time.perf_counter() - started) * 1000)
        for hop in response.history:
            log(f"  {hop.status_code} redirect from {hop.url}")
        log(f"{method} {response.url}: {response.status_code} in {elapsed} ms")
        status, title = response.status_code, ""
        succeeded = 200 <= status <= 299
        if method == "GET" and succeeded and is_html(response):
            title = read_title(response, config.read_timeout)
            log(f'  page title: "{title}"')
        result, reason = judge_response(url, response, title)
        # HEAD has no body, so a page that says "not found" with status 200
        # can only be spotted with GET
        needs_get = method == "HEAD" and (
            status in CONFIRM_WITH_GET or 500 <= status <= 599 or (succeeded and is_html(response))
        )
        return Outcome(
            result, reason, status_code=status, response_ms=elapsed,
            final_url=response.url if response.history else "", **details,
        ), needs_get


def check_url(session, url, config, log=silent):
    """HEAD, then GET where HEAD can't settle it. If both are sent, GET decides."""
    outcome, needs_get = request_once(session, "HEAD", url, config, log)
    if needs_get:
        outcome, _ = request_once(session, "GET", url, config, log)
    log(f"Result: {outcome.result} ({outcome.reason})")
    return replace(outcome, attempts=1)


# --- Many URLs ---------------------------------------------------------------

def pause(stop, seconds):
    """Wait, unless the run is stopping. Returns True if it is.

    Tests replace this function, never threading.Event.wait: Thread.start()
    uses that too, and the thread pool breaks if it doesn't really wait."""
    return stop.wait(seconds)


def check_pass(session, urls, config, log, stop):
    """Check every URL once: sites in parallel, one URL at a time per site."""
    def check_group(group):
        outcomes = {}
        for position, url in enumerate(group):
            if position and pause(stop, config.host_delay) or stop.is_set():
                break
            outcomes[url] = check_url(session, url, config, log)
        return outcomes

    results = {}
    with ThreadPoolExecutor(max_workers=config.workers, thread_name_prefix="link-check") as pool:
        futures = [pool.submit(check_group, group) for group in group_by_host(urls)]
        try:
            for future in as_completed(futures):
                results.update(future.result())
        except BaseException:
            stop.set()  # wake threads that are pausing, so the process can exit
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    return results


def check_urls(urls, config, log=silent):
    """Check distinct, checkable URLs. Returns {url: Outcome}.

    Broken links are tried once more after a wait; the second result stands.
    """
    stop = threading.Event()
    with make_session(config) as session:
        results = check_pass(session, urls, config, log, stop)
        broken = [url for url in urls if results[url].result == BROKEN]
        if broken:
            log(f"Waiting {config.retry_delay:g} seconds, then checking {len(broken)} broken link(s) again")
            pause(stop, config.retry_delay)
            for url, outcome in check_pass(session, broken, config, log, stop).items():
                results[url] = replace(outcome, attempts=2)
    return results

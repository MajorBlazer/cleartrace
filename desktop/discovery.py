"""Bounded, read-only searches through the documented Brave Web Search API."""
from dataclasses import dataclass
from http.client import HTTPException
import json
import re
from threading import Event
from unicodedata import category
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


SEARCH_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"
COMMON_DOMAINS = ("spokeo.com", "whitepages.com", "fastpeoplesearch.com",
                  "truthfinder.com", "intelius.com")
MAX_BROKERS = 20
RESULT_LIMIT = 20
RESPONSE_LIMIT = 1024 * 1024
DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")


@dataclass(frozen=True)
class Candidate:
    url: str
    title: str


@dataclass(frozen=True)
class ScanResult:
    candidates: tuple[Candidate, ...] = ()
    error: str = ""
    limited: bool = False


@dataclass
class TrackedListing:
    indexed: bool | None = None
    status: str = "Awaiting recheck"

    def update(self, url, result):
        if any(candidate.url == url for candidate in result.candidates):
            self.status = {None: "Indexed", True: "Still indexed", False: "Indexed after a miss"}[self.indexed]
            self.indexed = True
        elif result.error or result.limited:
            self.status = "Inconclusive"
        else:
            self.status = "Not returned by index"
            self.indexed = False


def public_term(value):
    # Keep search operators outside the quoted term, including smart double quotes.
    if any(char in value for char in ('"', '“', '”', '\\')):
        raise ValueError("Enter a public name or username without double quotes or backslashes.")
    if any(category(char) in {"Cc", "Cs", "Zl", "Zp"} for char in value):
        raise ValueError("Enter the name or username on one line.")
    term = " ".join(value.split())
    if not term or len(term) > 120:
        raise ValueError("Enter a public name or username of up to 120 characters.")
    return term


def https_url(value, domain=None):
    """Accept a standard HTTPS URL, optionally on a broker's DNS domain."""
    if (not isinstance(value, str) or len(value) > 2048
            or "\\" in value or any(char.isspace() or ord(char) < 32 or ord(char) == 127
                                    for char in value)):
        return None
    try:
        parts = urlsplit(value)
        host = parts.hostname
        if (parts.scheme != "https" or not host or not DOMAIN.fullmatch(host)
                or parts.username is not None or parts.password is not None
                or parts.port not in (None, 443)):
            return None
    except ValueError:
        return None
    if domain and host != domain and not host.endswith("." + domain):
        return None
    return urlunsplit(("https", host, parts.path or "/", parts.query, ""))


class RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def parse_results(payload, domain, expected_query):
    if not isinstance(payload, dict) or payload.get("type") != "search":
        raise ValueError("Unexpected search response")
    query = payload.get("query")
    if not isinstance(query, dict) or query.get("original") != expected_query:
        raise ValueError("Missing search metadata")
    if payload.get("web") is None:
        rows = []
    else:
        web = payload["web"]
        if not isinstance(web, dict) or not isinstance(web.get("results"), list):
            raise ValueError("Invalid web results")
        rows = web["results"]
    limited = query.get("more_results_available") is not False or bool(query.get("altered"))
    candidates = {}
    for row in rows[:RESULT_LIMIT]:
        if not isinstance(row, dict) or not isinstance(row.get("url"), str):
            raise ValueError("Invalid search result")
        url = https_url(row["url"], domain)
        if not url:
            # Discard HTTP, off-domain or malformed results without treating the
            # response as a complete negative observation.
            limited = True
            continue
        title = row.get("title")
        title = " ".join(title.split())[:200] if isinstance(title, str) else ""
        candidates.setdefault(url, Candidate(url, title or url))
    return ScanResult(tuple(candidates.values()), limited=limited or len(rows) > RESULT_LIMIT)


def search_brave(term, domain, token, *, opener=None):
    term = public_term(term)
    if not DOMAIN.fullmatch(domain):
        return ScanResult(error="Invalid broker domain"), False
    query = f'"{term}" site:{domain}'
    params = urlencode({
        "q": query,
        "count": RESULT_LIMIT,
        "result_filter": "web",
        "operators": "true",
        "operators_fallback": "false",
        "spellcheck": "false",
        "text_decorations": "false",
    })
    try:
        request = Request(f"{SEARCH_ENDPOINT}?{params}", headers={
            "Accept": "application/json",
            "User-Agent": "ClearTrace Desktop",
            "X-Subscription-Token": token,
        })
        open_search = opener if opener is not None else build_opener(RejectRedirects()).open
        with open_search(request, timeout=10) as response:
            if response.headers.get_content_type() != "application/json":
                return ScanResult(error="Unexpected provider response"), True
            body = response.read(RESPONSE_LIMIT + 1)
        if len(body) > RESPONSE_LIMIT:
            return ScanResult(error="Provider response exceeded the size limit"), True
        return parse_results(json.loads(body), domain, query), False
    except HTTPError as exc:
        with exc:
            if exc.code in (401, 403):
                return ScanResult(error="Provider denied access. Check the API key and plan."), True
            if exc.code == 429:
                return ScanResult(error="Provider rate or usage limit reached. Check your plan before retrying."), True
            return ScanResult(error=f"Provider returned HTTP {exc.code}"), True
    except (OSError, HTTPException):
        return ScanResult(error="Could not connect to the search provider"), True
    except (ValueError, RecursionError):
        return ScanResult(error="Invalid provider response or API key"), True


def scan_brokers(term, domains, token, cancelled: Event, *, search=search_brave):
    """Yield each broker outcome. One in-flight request and one second between calls."""
    if not 1 <= len(domains) <= MAX_BROKERS:
        raise ValueError(f"Select 1 to {MAX_BROKERS} brokers.")
    stop = False
    for index, domain in enumerate(domains):
        if cancelled.is_set() or (index and not stop and cancelled.wait(1)):
            return
        if stop:
            yield domain, ScanResult(error="Skipped after a provider failure")
        else:
            result, stop = search(term, domain, token)
            yield domain, result

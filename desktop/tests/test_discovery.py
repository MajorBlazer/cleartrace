from email.message import Message
from io import BytesIO
import json
from threading import Event
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from discovery import (Candidate, RejectRedirects, ScanResult, TrackedListing,
                       https_url, public_term, scan_brokers, search_brave)


NAME = "Zinnelia Fictionvale"
DOMAIN = "lookup.example"
LISTING = "https://lookup.example/person/zinnelia-fictionvale?id=100"
QUERY = f'"{NAME}" site:{DOMAIN}'


class Response(BytesIO):
    def __init__(self, payload, content_type="application/json"):
        super().__init__(json.dumps(payload).encode("utf-8"))
        self.headers = Message()
        self.headers["Content-Type"] = content_type


def payload(urls=(), **query_meta):
    query = {"original": QUERY, "more_results_available": False, **query_meta}
    return {"type": "search", "query": query, "web": {"results": [
        {"url": url, "title": NAME} for url in urls
    ]}}


class SearchTests(unittest.TestCase):
    def test_request_uses_documented_endpoint_and_scopes_candidates(self):
        opener = Mock(return_value=Response(payload([
            LISTING, LISTING + "#top", "https://sub.lookup.example/record/2",
            "https://lookup.example.attacker.example/record/3",
            "https://spoof.example/lookup.example",
        ])))
        result, stop = search_brave(NAME, DOMAIN, "fictional-api-key", opener=opener)
        request = opener.call_args.args[0]
        self.assertEqual(urlsplit(request.full_url).netloc, "api.search.brave.com")
        self.assertEqual(parse_qs(urlsplit(request.full_url).query)["q"], [QUERY])
        self.assertEqual(request.get_header("X-subscription-token"), "fictional-api-key")
        self.assertNotIn("fictional-api-key", request.full_url)
        self.assertEqual(result.candidates, (
            Candidate(LISTING, NAME), Candidate("https://sub.lookup.example/record/2", NAME),
        ))
        self.assertTrue(result.limited)
        self.assertFalse(stop)

    def test_complete_empty_response_is_distinct_from_partial_or_error(self):
        examples = [
            (payload(), False, False),
            ({"type": "search", "query": {"original": QUERY, "more_results_available": False}}, False, False),
            (payload(more_results_available=True), True, False),
            (payload(more_results_available=None), True, False),
            (payload(altered="another query"), True, False),
            (payload(original="wrong query"), False, True),
            ({"type": "error"}, False, True),
            ({"type": "search", "query": {"original": QUERY}, "web": {"results": "oops"}}, False, True),
        ]
        for body, limited, failed in examples:
            with self.subTest(body=body):
                result, stop = search_brave(NAME, DOMAIN, "key", opener=Mock(return_value=Response(body)))
                self.assertEqual(result.limited, limited)
                self.assertEqual(bool(result.error), failed)
                self.assertEqual(stop, failed)
                self.assertEqual(result.candidates, ())

    def test_html_and_http_errors_are_not_empty_successes(self):
        result, stop = search_brave(NAME, DOMAIN, "key", opener=Mock(
            return_value=Response({}, "text/html")))
        self.assertTrue(stop)
        self.assertTrue(result.error)
        for code in (302, 401, 403, 429, 503):
            with self.subTest(code=code):
                error = HTTPError("https://api.search.brave.com", code, "example", {}, BytesIO())
                result, stop = search_brave(NAME, DOMAIN, "key", opener=Mock(side_effect=error))
                self.assertTrue(stop)
                self.assertTrue(result.error)
                self.assertEqual(result.candidates, ())

    def test_redirect_handler_blocks_forwarding_the_api_key(self):
        self.assertIsNone(RejectRedirects().redirect_request(
            None, None, 302, "", {}, "https://attacker.example"))

    def test_invalid_urls_and_search_operators_cannot_change_the_destination(self):
        for url in ("http://lookup.example/p", "https://lookup.example:123/p",
                    "https://lookup.example@attacker.example", "https://lookup.example\\@evil.example/",
                    "https://@lookup.example/", "https://lookup.example/a\nb",
                    "https://evil.example/?next=lookup.example", "https://lookup.example.invalid:abc"):
            with self.subTest(url=url):
                self.assertIsNone(https_url(url, DOMAIN))
        self.assertEqual(https_url("https://LOOKUP.EXAMPLE:443/a?id=1#top", DOMAIN),
                         "https://lookup.example/a?id=1")
        self.assertEqual(public_term("  Zinnelia  Fictionvale "), NAME)
        for term in ('Zinnelia" site:elsewhere', "Zinnelia\nFictionvale", "“Quote”", "N" * 121):
            with self.subTest(term=term), self.assertRaises(ValueError):
                public_term(term)

    def test_serial_batch_stops_after_provider_error(self):
        search = Mock(return_value=(ScanResult(error="Rate limited"), True))
        results = dict(scan_brokers(NAME, (DOMAIN, "other.example"), "key", Event(), search=search))
        self.assertEqual(search.call_count, 1)
        self.assertEqual(results[DOMAIN].error, "Rate limited")
        self.assertIn("Skipped", results["other.example"].error)

    def test_cancellation_prevents_additional_calls(self):
        cancelled = Event()
        search = Mock(return_value=(ScanResult(), False))
        results = scan_brokers(NAME, (DOMAIN, "other.example"), "key", cancelled, search=search)
        self.assertEqual(next(results)[0], DOMAIN)
        cancelled.set()
        self.assertEqual(list(results), [])
        self.assertEqual(search.call_count, 1)

    def test_tracking_distinguishes_exact_hits_misses_and_inconclusive_checks(self):
        tracking = TrackedListing()
        present = ScanResult((Candidate(LISTING, NAME),), limited=True)
        tracking.update(LISTING, present)
        self.assertEqual(tracking.status, "Indexed")
        for result in (ScanResult(limited=True), ScanResult(error="Rate limited")):
            tracking.update(LISTING, result)
            self.assertEqual(tracking.status, "Inconclusive")
            self.assertTrue(tracking.indexed)
        tracking.update(LISTING, ScanResult((Candidate(LISTING + "0", NAME),)))
        self.assertEqual(tracking.status, "Not returned by index")
        tracking.update(LISTING, present)
        self.assertEqual(tracking.status, "Indexed after a miss")


if __name__ == "__main__":
    unittest.main()

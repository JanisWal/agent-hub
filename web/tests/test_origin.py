"""Requests that change something are taken only from the hub's own pages (deps.cross_site)."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from app.deps import cross_site


def request(method="POST", **headers):
    return SimpleNamespace(method=method, headers={k.replace("_", "-"): v for k, v in headers.items()})


class CrossSiteTest(unittest.TestCase):
    def test_the_browser_says_where_a_request_comes_from(self):
        for site, refused in (("same-origin", False), ("none", False), ("same-site", True), ("cross-site", True)):
            self.assertEqual(cross_site(request(sec_fetch_site=site, host="hub.example.com")), refused, site)

    def test_without_that_header_the_origin_must_be_the_hub(self):
        home = "192.168.1.5:8080"
        self.assertFalse(cross_site(request(origin=f"http://{home}", host=home)))
        for origin in ("http://192.168.1.5:9000", "https://evil.example", "null", ""):
            self.assertTrue(cross_site(request(origin=origin, host=home)), origin)

    def test_the_public_address_counts_too(self):
        with mock.patch.dict(os.environ, {"HUB_BASE_URL": "https://hub.example.com"}):
            self.assertFalse(cross_site(request(origin="https://hub.example.com", host="web:8000")))
            self.assertTrue(cross_site(request(origin="https://other.example.com", host="web:8000")))

    def test_reading_and_programs_without_a_browser_pass(self):
        self.assertFalse(cross_site(request("GET", sec_fetch_site="cross-site")))
        self.assertFalse(cross_site(request(host="web:8000")))          # the runner sends neither header


if __name__ == "__main__":
    unittest.main()

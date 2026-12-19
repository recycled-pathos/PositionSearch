"""Tests for strict link safety, redirect validation, and 86-university multi-country config integrity."""

from __future__ import annotations

import unittest
from pathlib import Path

import httpx
import yaml

from scraper.fetch import SafeFetcher
from scraper.safety import is_allowed_url, resolve_and_validate_link, sanitize_public_url

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestSafetyValidation(unittest.TestCase):
    def test_allowlist_blocks_untrusted_and_lookalikes(self) -> None:
        allowed = ["udk-berlin.de", "stellenticket.de"]
        self.assertTrue(is_allowed_url("https://www.udk-berlin.de/universitaet/stellenausschreibungen/", allowed))
        self.assertTrue(is_allowed_url("https://udk-berlin.de/jobs/123.pdf", allowed))
        self.assertTrue(is_allowed_url("https://jobs.stellenticket.de/de/offers/1", allowed))

        # Lookalike domain MUST fail
        self.assertFalse(is_allowed_url("https://evil-udk-berlin.de/jobs", allowed))
        self.assertFalse(is_allowed_url("https://udk-berlin.de.attacker.com/jobs", allowed))
        # HTTP (non-HTTPS) MUST fail
        self.assertFalse(is_allowed_url("http://www.udk-berlin.de/jobs", allowed))
        # Credentials in URL MUST fail
        self.assertFalse(is_allowed_url("https://user:pass@www.udk-berlin.de/jobs", allowed))
        # Dangerous schemes MUST fail
        self.assertFalse(is_allowed_url("javascript:alert(1)", allowed))
        self.assertFalse(is_allowed_url("data:text/html,<script>alert(1)</script>", allowed))
        self.assertFalse(is_allowed_url("mailto:jobs@udk-berlin.de", allowed))
        # IP literals & localhost MUST fail
        self.assertFalse(is_allowed_url("https://127.0.0.1/jobs", ["127.0.0.1"]))
        self.assertFalse(is_allowed_url("https://localhost/jobs", ["localhost"]))
        # Disallowed file extensions MUST fail
        self.assertFalse(is_allowed_url("https://www.udk-berlin.de/files/malware.exe", allowed))
        self.assertFalse(is_allowed_url("https://www.udk-berlin.de/files/archive.zip", allowed))
        self.assertFalse(is_allowed_url("https://www.udk-berlin.de/img/banner.jpg", allowed))

    def test_resolve_and_sanitize_strips_fragments(self) -> None:
        url = resolve_and_validate_link(
            "/stellen/123#section",
            "https://www.khm.de/hochschule/jobs/",
            ["khm.de"],
        )
        self.assertEqual(url, "https://www.khm.de/stellen/123")
        self.assertIsNone(
            resolve_and_validate_link("https://evil.example/foo", "https://www.khm.de/", ["khm.de"])
        )
        self.assertEqual(sanitize_public_url("https://KHM.DE/jobs#top"), "https://khm.de/jobs")

    def test_fetcher_blocks_open_redirect_outside_allowlist(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/robots.txt":
                return httpx.Response(404)
            if request.url.path == "/open-redirect":
                return httpx.Response(302, headers={"Location": "https://evil.example/trap"})
            if request.url.path == "/safe-redirect":
                return httpx.Response(301, headers={"Location": "/final-jobs"})
            if request.url.path == "/final-jobs":
                return httpx.Response(200, headers={"Content-Type": "text/html"}, text="<html>OK</html>")
            return httpx.Response(404)

        fetcher = SafeFetcher(min_interval=0, transport=httpx.MockTransport(handler))
        try:
            blocked = fetcher.get("https://www.khm.de/open-redirect", ["khm.de"])
            self.assertFalse(blocked.ok)
            self.assertIn("Blocked redirect", blocked.error or "")

            allowed = fetcher.get("https://www.khm.de/safe-redirect", ["khm.de"])
            self.assertTrue(allowed.ok)
            self.assertEqual(allowed.url, "https://www.khm.de/final-jobs")
        finally:
            fetcher.close()

    def test_all_86_universities_config_valid_and_allowlisted(self) -> None:
        cfg_path = REPO_ROOT / "config" / "universities.yaml"
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        unis = data.get("universities", [])
        self.assertEqual(len(unis), 86, f"Expected 86 institutions, found {len(unis)}")

        valid_countries = {"DE", "DK", "SE", "NO", "FI", "CA"}
        country_counts: dict[str, int] = {c: 0 for c in valid_countries}
        seen_ids: set[str] = set()
        for uni in unis:
            uid = uni["id"]
            self.assertNotIn(uid, seen_ids, f"Duplicate university id: {uid}")
            seen_ids.add(uid)
            country = uni.get("country", "DE")
            self.assertIn(country, valid_countries, f"Invalid country for {uid}: {country}")
            country_counts[country] += 1
            allowed = uni["allowed_domains"]
            self.assertTrue(allowed, f"Empty allowed_domains for {uid}")
            self.assertTrue(
                is_allowed_url(uni["homepage"], allowed),
                f"Homepage not allowlisted for {uid}: {uni['homepage']}",
            )
            self.assertTrue(
                is_allowed_url(uni["jobs_url"], allowed),
                f"jobs_url not allowlisted for {uid}: {uni['jobs_url']}",
            )
            if uni.get("workday_url"):
                self.assertTrue(
                    is_allowed_url(uni["workday_url"], allowed),
                    f"workday_url not allowlisted for {uid}: {uni['workday_url']}",
                )
            for fb in uni.get("fallback_urls") or []:
                self.assertTrue(
                    is_allowed_url(fb, allowed),
                    f"fallback_url not allowlisted for {uid}: {fb}",
                )
            for ex in uni.get("extra_urls") or []:
                self.assertTrue(
                    is_allowed_url(ex, allowed),
                    f"extra_url not allowlisted for {uid}: {ex}",
                )

        self.assertEqual(country_counts["DE"], 51)
        self.assertGreaterEqual(country_counts["DK"], 6)
        self.assertGreaterEqual(country_counts["SE"], 6)
        self.assertGreaterEqual(country_counts["NO"], 5)
        self.assertGreaterEqual(country_counts["FI"], 5)
        self.assertGreaterEqual(country_counts["CA"], 8)


if __name__ == "__main__":
    unittest.main()

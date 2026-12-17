"""Tests for HTML/RSS adapters, fallback discovery, pipeline state retention, and Atom feed XML."""

from __future__ import annotations

import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import httpx

from scraper.adapters.html_list import discover_fallback_jobs_url, extract_jobs_from_html
from scraper.adapters.rss_json import extract_jobs_from_feed
from scraper.feeds import generate_atom_feed
from scraper.fetch import SafeFetcher
from scraper.main import run_pipeline

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE_HTML = (REPO_ROOT / "tests" / "fixtures" / "udk_jobs_sample.html").read_text(encoding="utf-8")


class TestAdaptersAndFeeds(unittest.TestCase):
    def test_html_adapter_extracts_valid_jobs_and_blocks_external_links(self) -> None:
        uni_cfg = {
            "id": "udk-berlin",
            "allowed_domains": ["udk-berlin.de"],
        }
        jobs = extract_jobs_from_html(
            FIXTURE_HTML,
            "https://www.udk-berlin.de/universitaet/stellenausschreibungen/",
            uni_cfg,
        )
        urls = [j.url for j in jobs]
        self.assertEqual(len(jobs), 4)
        self.assertTrue(all(u.startswith("https://www.udk-berlin.de/") for u in urls))
        self.assertFalse(any("untrusted-external-tracker" in u for u in urls))
        self.assertFalse(any("impressum" in u or "datenschutz" in u for u in urls))
        self.assertTrue(any(j.source_kind == "pdf" for j in jobs))

    def test_fallback_homepage_discovery(self) -> None:
        home_html = """
        <html><body>
          <a href="https://external-spam.example/jobs">Jobs</a>
          <a href="/hochschule/stellenausschreibungen/">Stellenausschreibungen</a>
        </body></html>
        """
        discovered = discover_fallback_jobs_url(home_html, "https://www.khm.de/", ["khm.de"])
        self.assertEqual(discovered, "https://www.khm.de/hochschule/stellenausschreibungen/")

    def test_rss_feed_adapter(self) -> None:
        rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>Professur Medienkunst &amp; Creative Coding (W2)</title>
            <link>https://www.uni-weimar.de/stellen/medienkunst</link>
            <description>Fakultät Kunst und Gestaltung, Medienkunst.</description>
          </item>
          <item>
            <title>Untrusted External Item</title>
            <link>https://evil.example/job</link>
            <description>Should be dropped.</description>
          </item>
        </channel></rss>"""
        jobs = extract_jobs_from_feed(rss_xml, "https://www.uni-weimar.de/rss.xml", {
            "id": "bauhaus-weimar",
            "allowed_domains": ["uni-weimar.de"],
        })
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].url, "https://www.uni-weimar.de/stellen/medienkunst")

    def test_end_to_end_pipeline_and_transient_error_retention(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
            # Seed a previous jobs.json with an active job at kh-berlin (which will simulate HTTP 503)
            prev_file = tmp / "prev_jobs.json"
            prev_file.write_text(json.dumps({
                "jobs": [
                    {
                        "job_id": "retained00000001",
                        "content_hash": "hash_retained",
                        "university_id": "kh-berlin",
                        "university_name": "Weißensee Kunsthochschule Berlin",
                        "university_short": "khb Berlin",
                        "city": "Berlin",
                        "state": "Berlin",
                        "tier": "public_art_uni",
                        "title": "Werkstattleitung Digitalwerkstatt & Prototyping (m/w/d)",
                        "url": "https://www.kh-berlin.de/service/careers/digitalwerkstatt",
                        "snippet": "Digitalwerkstatt, 3D-Druck, Sensorik.",
                        "det_score": 6,
                        "categories": ["electronics_workshops"],
                        "matched_keywords": ["digitalwerkstatt", "prototyping"],
                        "role_type": "workshop_lab",
                        "is_student_role": False,
                        "pay_grade": "TV-L E11",
                        "deadline": "2028-05-01",
                        "llm_classified": False,
                        "llm_relevant": None,
                        "llm_confidence": None,
                        "llm_categories": [],
                        "summary_en": "",
                        "status_tier": "matched",
                        "first_seen": "2026-12-01T10:00:00Z",
                        "last_seen": now_iso,
                    }
                ]
            }), encoding="utf-8")

            def handler(request: httpx.Request) -> httpx.Response:
                if request.url.path == "/robots.txt":
                    return httpx.Response(404)
                if request.url.host == "www.udk-berlin.de":
                    return httpx.Response(200, headers={"Content-Type": "text/html"}, text=FIXTURE_HTML)
                if request.url.host == "www.kh-berlin.de":
                    return httpx.Response(503, text="Service Unavailable")
                return httpx.Response(404)

            out_dir = tmp / "out"
            with SafeFetcher(min_interval=0, transport=httpx.MockTransport(handler)) as fetcher:
                jobs, statuses = run_pipeline(
                    config_path=REPO_ROOT / "config" / "universities.yaml",
                    taxonomy_path=REPO_ROOT / "config" / "taxonomy.yaml",
                    output_dir=out_dir,
                    previous_file=prev_file,
                    use_llm=False,
                    limit_unis=2,
                    max_detail_fetches=0,
                    site_url="https://example.github.io/art-jobs",
                    fetcher=fetcher,
                )

            # UdK matched 3 (including 1 SHK student role; Buchhaltung excluded), kh-berlin retained 1 cached job
            self.assertEqual(len(statuses), 2)
            self.assertEqual(statuses[0]["status"], "ok")
            self.assertEqual(statuses[1]["status"], "cached_fallback")
            self.assertTrue(any(j["job_id"] == "retained00000001" for j in jobs))
            self.assertTrue(any(j["is_student_role"] for j in jobs))
            self.assertFalse(any("Buchhaltung" in j["title"] for j in jobs))

            # Verify valid Atom 1.0 XML feed (excluding student roles from default RSS feed)
            feed_text = (out_dir / "feed.xml").read_text(encoding="utf-8")
            root = ET.fromstring(feed_text)
            entries = root.findall("{http://www.w3.org/2005/Atom}entry")
            self.assertEqual(len(entries), 3)  # 2 UdK non-student + 1 kh-berlin retained

    def test_atom_feed_xml_escaping(self) -> None:
        xml_str = generate_atom_feed(
            [
                {
                    "job_id": "1234",
                    "university_short": "KHM Köln",
                    "university_name": "Kunsthochschule für Medien Köln",
                    "title": "Media Art & AI <Lab> Lead",
                    "url": "https://www.khm.de/jobs/1?a=1&b=2",
                    "city": "Köln",
                    "categories": ["ai_in_art"],
                    "status_tier": "matched",
                    "is_student_role": False,
                    "first_seen": "2026-12-17T12:00:00Z",
                    "summary_en": "AI & robotics lab role.",
                }
            ],
            updated_iso="2026-12-17T12:00:00Z",
            site_url="https://user.github.io/PositionSearch",
        )
        root = ET.fromstring(xml_str)
        self.assertEqual(root.tag, "{http://www.w3.org/2005/Atom}feed")


if __name__ == "__main__":
    unittest.main()

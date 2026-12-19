"""Tests for HTML/RSS adapters, fallback discovery, pipeline state retention, and Atom feed XML."""

from __future__ import annotations

import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import httpx

from scraper.adapters.bite import extract_jobs_from_bite, find_bite_inline_keys, find_bite_listings
from scraper.adapters.html_list import (
    discover_fallback_jobs_url,
    extract_jobs_from_html,
    is_genuine_job_posting,
    scrape_university,
)
from scraper.adapters.rss_json import extract_jobs_from_feed
from scraper.adapters.workday import extract_jobs_from_workday, find_workday_sites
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
                "schema_version": 4,
                "jobs": [
                    {
                        "job_id": "retained00000001",
                        "content_hash": "hash_retained",
                        "university_id": "kh-berlin",
                        "university_name": "Weißensee Kunsthochschule Berlin",
                        "university_short": "khb Berlin",
                        "country": "DE",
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

    def test_genuine_job_posting_gate_rejects_v1_false_positives(self) -> None:
        false_positives = [
            (
                "Geänderte Bewerbungsfrist: 31. März 2027 Bewerbungsschluss für das Wintersemester 2027/28",
                "https://www.hbksaar.de/bewerbung-informationen",
                "Bewerbung für das Studium im Wintersemester.",
            ),
            (
                "Design, Kunst und Kultur",
                "https://www.th-koeln.de/studium/design-kunst-und-kultur_135138.php",
                "Studiengänge im Bereich Design, Kunst und Kultur.",
            ),
            (
                "Klang und Realität",
                "https://www.rsh-duesseldorf.de/studiengaenge/master/klang-und-realitaet",
                "Master Studiengang Klang und Realität.",
            ),
            (
                "Musik & Medien",
                "https://www.rsh-duesseldorf.de/studienbewerbung/anforderungen/bachelor/musik-medien",
                "Anforderungen für die Eignungsprüfung.",
            ),
            (
                "Berufungsmonitor",
                "https://www.khm.de/berufungsmonitor/",
                "Übersicht laufender Berufungsverfahren an der KHM.",
            ),
            (
                "Fachbereich Gestaltung",
                "https://www.hs-mainz.de/hochschule/organisation/fachbereiche/fachbereich-gestaltung/",
                "Kommunikationsdesign, Innenarchitektur, Zeitbasierte Medien.",
            ),
            (
                "Jobbörse für Studierende",
                "https://jobboerse.th-nuernberg.de/",
                "Stellenangebote für Studierende.",
            ),
            (
                "Preis für starke Erzählkunst Selya Kostova erhält Dock 11 Comic Award 2026",
                "https://www.hbksaar.de/news/reader/preis-fuer-starke-erzaehlkunst",
                "Auszeichnung für Absolventin.",
            ),
            (
                "Kunsthistoriker Michael Tymkiw wird Direktor des documenta Instituts in Kassel",
                "https://kunsthochschulekassel.de/news/michael-tymkiw.html",
                "Neuer Direktor berufen.",
            ),
        ]
        for title, url, snippet in false_positives:
            self.assertFalse(
                is_genuine_job_posting(title, url, snippet, "html"),
                f"Should have rejected non-job page: {title} ({url})",
            )

        # Real job postings MUST pass
        self.assertTrue(
            is_genuine_job_posting(
                "Stellenausschreibung Meister/-in Veranstaltungstechnik (m/w/d)",
                "https://hfm-karlsruhe.de/files/261215_Stellenausschreibung.pdf",
                "TV-L E9b, Bewerbungsfrist 15.01.2027",
                "pdf",
            )
        )
        self.assertTrue(
            is_genuine_job_posting(
                "Professur für das Lehrgebiet Experimental Film, Moving Image (m/w/d)",
                "https://jobs.khm.de/jobposting/879258177a75dcf4b899e2b6fd620e5cd53034b40",
                "Besoldungsgruppe W3",
                "bite",
            )
        )

    def test_bite_adapter_parses_postings_and_ignores_seo_keywords(self) -> None:
        html = '<div data-bite-jobs-api-listing="kunsthochschule-fuer-medien-koeln:lehre-listing"></div>'
        listings = find_bite_listings(html)
        self.assertEqual(listings, [("kunsthochschule-fuer-medien-koeln", "lehre-listing")])

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "cs-assets.b-ite.com":
                return httpx.Response(
                    200,
                    text='a.createClient({key:"140bf5d67661d5eb44d541b3542ae8dd051262aa"})',
                )
            if request.url.host == "jobs.b-ite.com" and request.url.path == "/api/v1/postings/search":
                return httpx.Response(
                    200,
                    json={
                        "jobPostings": [
                            {
                                "id": "abc123",
                                "title": "Professur für Experimental Film, Moving Image (m/w/d)",
                                "url": "https://jobs.khm.de/jobposting/879258177a75dcf4b899e2b6fd620e5cd53034b40",
                                "endsOn": "2027-01-08T22:59:00+00:00",
                                "description": "Vollzeit W3.",
                                "keywords": ["SEO_SPAM_ELEKTRONIKWERKSTATT_DO_NOT_INCLUDE"],
                            }
                        ]
                    },
                )
            if request.url.host == "jobs.khm.de" and request.url.path.endswith("/raw"):
                return httpx.Response(
                    200,
                    text="<html><body><h1>Professur W3</h1><p>Mediale Künste und Bewegtbild.</p></body></html>",
                )
            return httpx.Response(404)

        jobs = extract_jobs_from_bite(
            listings,
            {"id": "khm-koeln", "allowed_domains": ["khm.de", "b-ite.com"]},
            max_detail_fetches=5,
            transport=httpx.MockTransport(handler),
        )
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].source_kind, "bite")
        self.assertEqual(jobs[0].published_hint, "Bewerbungsfrist: 2027-01-08")
        self.assertIn("Mediale Künste", jobs[0].snippet)
        self.assertNotIn("SEO_SPAM_ELEKTRONIKWERKSTATT_DO_NOT_INCLUDE", jobs[0].snippet)

    def test_maintenance_mode_detection(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/robots.txt":
                return httpx.Response(404)
            if request.url.path == "/stellenausschreibungen":
                return httpx.Response(404)
            if request.url.path == "/":
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/html"},
                    text="<html><body><h2>Wegen Wartungsarbeiten ist die Webseite der Kunstakademie aktuell nicht erreichbar.</h2></body></html>",
                )
            return httpx.Response(404)

        uni = {
            "id": "kunstakademie-muenster",
            "homepage": "https://www.kunstakademie-muenster.de/",
            "jobs_url": "https://www.kunstakademie-muenster.de/stellenausschreibungen",
            "allowed_domains": ["kunstakademie-muenster.de"],
        }
        with SafeFetcher(min_interval=0, transport=httpx.MockTransport(handler)) as fetcher:
            jobs, resolved, status, note = scrape_university(uni, fetcher)
        self.assertEqual(jobs, [])
        self.assertEqual(status, "site_maintenance")
        self.assertIn("Wartungsarbeiten", note)

    def test_workday_adapter_and_nordic_ats_detection(self) -> None:
        html = '<a href="https://aalto.wd3.myworkdayjobs.com/en-US/aalto">Open positions</a>'
        sites = find_workday_sites(html)
        self.assertEqual(sites, [("aalto", "wd3.myworkdayjobs.com", "aalto")])

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/wday/cxs/aalto/aalto/jobs":
                return httpx.Response(
                    200,
                    json={
                        "jobPostings": [
                            {
                                "title": "Workshop Master in Physical Computing & Electronics",
                                "externalPath": "/job/Espoo/Workshop-Master_R12345",
                                "locationsText": "Espoo, Finland",
                                "postedOn": "Posted Today",
                                "bulletFields": ["R12345", "School of Arts, Design and Architecture"],
                            }
                        ]
                    },
                )
            return httpx.Response(404)

        jobs = extract_jobs_from_workday(
            sites,
            {
                "id": "fi-aalto-arts",
                "allowed_domains": ["aalto.fi", "myworkdayjobs.com"],
                "context_required": False,
            },
            transport=httpx.MockTransport(handler),
        )
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].source_kind, "workday")
        self.assertEqual(
            jobs[0].url,
            "https://aalto.wd3.myworkdayjobs.com/aalto/job/Espoo/Workshop-Master_R12345",
        )
        self.assertTrue(
            is_genuine_job_posting(jobs[0].title, jobs[0].url, jobs[0].snippet, "workday")
        )

        # Verify Nordic ATS URLs pass the genuine-job gate
        nordic_cases = [
            (
                "Adjunkt i interaktionsdesign",
                "https://candidate.hr-manager.net/ApplicationInit.aspx?cid=5001&ProjectId=180123",
                "Royal Danish Academy",
            ),
            (
                "Universitetslektor i medieteknik",
                "https://web103.reachmee.com/ext/I005/1234/job?site=5&rmpage=job&rmjob=999",
                "Konstfack",
            ),
            (
                "Førsteamanuensis i lydkunst og nye medier",
                "https://www.jobbnorge.no/en/available-jobs/job/265001/associate-professor",
                "KHiO Oslo",
            ),
            (
                "Yliopistonlehtori, mediataide",
                "https://taiy.varbi.com/what:job/jobID:750012/",
                "Uniarts Helsinki",
            ),
        ]
        for title, url, snippet in nordic_cases:
            self.assertTrue(
                is_genuine_job_posting(title, url, snippet, "html"),
                f"Nordic ATS job should pass gate: {title} ({url})",
            )

    def test_burg_halle_hfg_karlsruhe_and_root_selector_regressions(self) -> None:
        # 1. Burg Halle: /artikel/a/... job cards with 4-token (w/m/d/x) and .card-title,
        #    while exhibition /artikel/a/... links must still be rejected.
        burg_html = """
        <html><body>
          <main>
            <a class="card-inner" href="/artikel/a/kuenstlerischer-mitarbeiterin-w-m-d-x-kommunikationsdesign-informationsdesign">
              <div class="card-label">Stellen</div>
              <div class="card-title">Künstlerische*r Mitarbeiter*in (w/m/d/x) Kommunikationsdesign/Informationsdesign</div>
            </a>
            <a class="card-inner" href="/artikel/a/ausstellung-systems-miracles">
              <div class="card-label">Ausstellung</div>
              <div class="card-title">Ausstellung Systems &amp; Miracles</div>
            </a>
          </main>
        </body></html>
        """
        burg_uni = {
            "id": "burg-halle",
            "allowed_domains": ["burg-halle.de"],
        }
        burg_jobs = extract_jobs_from_html(
            burg_html, "https://www.burg-halle.de/institution/stellenausschreibungen", burg_uni
        )
        verified_burg = [j for j in burg_jobs if is_genuine_job_posting(j.title, j.url, j.snippet, j.source_kind)]
        self.assertEqual(len(verified_burg), 1)
        self.assertEqual(
            verified_burg[0].title,
            "Künstlerische*r Mitarbeiter*in (w/m/d/x) Kommunikationsdesign/Informationsdesign",
        )

        # 2. HfG Karlsruhe: card anchor with category prefix <h5>Offene Stellen</h5> + <h1>title</h1>
        hfg_html = """
        <html><body><main>
          <a class="page-link" href="/aktuelles/stellenausschreibung-akademische-mitarbeit-produktdesign-mwithd-50/">
            <h5>Offene Stellen 07.12.2026</h5>
            <h1>Stellenausschreibung: Akademische Mitarbeit Produktdesign (m/w/d) – 50 %</h1>
          </a>
        </main></body></html>
        """
        hfg_jobs = extract_jobs_from_html(
            hfg_html, "https://hfg-karlsruhe.de/aktuelles/offene-stellen", {"id": "hfg-karlsruhe", "allowed_domains": ["hfg-karlsruhe.de"]}
        )
        verified_hfg = [j for j in hfg_jobs if is_genuine_job_posting(j.title, j.url, j.snippet, j.source_kind)]
        self.assertEqual(len(verified_hfg), 1)
        self.assertTrue(verified_hfg[0].title.startswith("Stellenausschreibung: Akademische Mitarbeit"))

        # 3. Root selector must NOT be hijacked by <div id="mainmenu"> or strip <form>-wrapped listings
        th_html = """
        <html><body>
          <div id="mainmenu" class="menu_container"><a href="/home">Startseite</a></div>
          <form action="/filter">
            <div class="item">
              <h2><span class="accordion-icon">+</span> Professur für Kreativtechnologien in 3D Animation und VFX</h2>
              <div class="tab"><p><a href="https://karriere.th-koeln.de/job/view/1704/professur-fuer-kreativtechnologien">Mehr</a></p></div>
            </div>
          </form>
        </body></html>
        """
        th_jobs = extract_jobs_from_html(
            th_html, "https://www.th-koeln.de/hochschule/stellenangebote_90041.php", {"id": "th-koeln-kisd", "allowed_domains": ["th-koeln.de"]}
        )
        verified_th = [j for j in th_jobs if is_genuine_job_posting(j.title, j.url, j.snippet, j.source_kind)]
        self.assertEqual(len(verified_th), 1)
        self.assertEqual(verified_th[0].title, "Professur für Kreativtechnologien in 3D Animation und VFX")

    def test_bite_iframe_quoted_key_inline_key_and_whitelabel_hosts(self) -> None:
        iframe_html = '<iframe src="https://cs-assets.b-ite.com/adbk-nuernberg/jobs-api.html"></iframe>'
        self.assertEqual(find_bite_listings(iframe_html), [("adbk-nuernberg", "main-listing")])

        legacy_html = '<script src="https://static.b-ite.com/js/jobs-api.js"></script><script>init({key:"d32bfbceb27e23e7a39d88817ff746acec914806"})</script>'
        self.assertEqual(find_bite_inline_keys(legacy_html), ["d32bfbceb27e23e7a39d88817ff746acec914806"])

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "cs-assets.b-ite.com":
                return httpx.Response(200, text='{"key":"755b8eb47beb764e10ba4dd688efc94e895ec49e"}')
            if request.url.host == "jobs.b-ite.com":
                return httpx.Response(
                    200,
                    json={
                        "jobPostings": [
                            {
                                "title": "Akademische*n Mitarbeiter*in für Grundlagen der Gestaltung (m/w/d)",
                                "url": "https://stelle.pro/jobposting/b28280767c3da1b9a26657fcd055095bdd3e55920",
                                "description": "Design & prototyping",
                            }
                        ]
                    },
                )
            return httpx.Response(404)

        jobs = extract_jobs_from_bite(
            [("adbk-nuernberg", "main-listing")],
            {"id": "abk-stuttgart", "allowed_domains": ["abk-stuttgart.de", "b-ite.com"]},
            max_detail_fetches=0,
            transport=httpx.MockTransport(handler),
        )
        self.assertEqual(len(jobs), 1)
        self.assertTrue(jobs[0].url.startswith("https://stelle.pro/jobposting/"))


if __name__ == "__main__":
    unittest.main()

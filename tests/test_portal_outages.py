"""Offline regression tests for postings that used to vanish while still open.

Covers ATS outages mistaken for closed jobs, two-crawl removal confirmation, portals that switch
between two URLs for one posting, Workday paging, and Technomedia job sitemaps.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

import httpx

from scraper.adapters.bite import extract_jobs_from_bite
from scraper.adapters.html_list import extract_jobs_from_html, scrape_university
from scraper.adapters.workday import extract_jobs_from_workday
from scraper.diff_monitor import _find_aliases
from scraper.fetch import SafeFetcher
from scraper.models import RawJob
from scraper.publish_agent_run import publish_agent_run
from tests.test_triage_queue import _full_text, _job_list, _StageA, _uni

WORKDAY_SITE = [("uni", "wd3.myworkdayjobs.com", "careers")]
WORKDAY_BASE = "https://uni.wd3.myworkdayjobs.com/careers"


def _iso(hours_ago: float = 0) -> str:
    moment = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=hours_ago)
    return moment.isoformat().replace("+00:00", "Z")


def _published(uid: str, url: str, title: str, **fields: Any) -> dict[str, Any]:
    return {
        "job_id": f"id-{url[-12:]}",
        "university_id": uid,
        "title": title,
        "url": url,
        "status_tier": "matched",
        "source": "monitored",
        "first_seen": _iso(72),
        "last_seen": _iso(20),
        **fields,
    }


def _workday_board(titles: list[str], failing: bool = False) -> tuple[httpx.MockTransport, list[tuple[str, int]]]:
    """A Workday API that, like the real one, reports total=0 on every page after the first."""
    calls: list[tuple[str, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method != "POST":
            return httpx.Response(404)
        body = json.loads(request.content)
        calls.append((body["searchText"], body["offset"]))
        if failing:
            return httpx.Response(429)
        page = titles[body["offset"] : body["offset"] + body["limit"]]
        postings = [{"title": t, "externalPath": f"/job/Espoo/{t.replace(' ', '-')}"} for t in page]
        return httpx.Response(200, json={"total": 0 if body["offset"] else len(titles), "jobPostings": postings})

    return httpx.MockTransport(handler), calls


class _PortalTestCase(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("scraper.fetch.ATS_RETRY_DELAY_SECONDS", 0)
        patcher.start()
        self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def stage(self, uni: dict[str, Any], *jobs: dict[str, Any]) -> _StageA:
        stage = _StageA(self.root, [uni])
        stage.published.parent.mkdir(parents=True)
        stage.published.write_text(json.dumps({"schema_version": 5, "jobs": list(jobs)}), encoding="utf-8")
        return stage

    def publish(self, stage: _StageA) -> dict[str, dict[str, Any]]:
        """Publish without any agent decisions and return the live jobs by URL."""
        stage.write_state("agent_decisions.json", {})
        publish_agent_run(stage.root)
        return {j["url"]: j for j in json.loads(stage.published.read_text(encoding="utf-8"))["jobs"]}

    def pending(self, stage: _StageA, uid: str) -> dict[str, Any]:
        doc = json.loads((stage.state / "pending_fetch_snapshots.json").read_text(encoding="utf-8"))
        return doc["universities"][uid]

    def backdate_missing(self, stage: _StageA, uid: str, hours: float) -> None:
        path = stage.state / "pending_fetch_snapshots.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        missing = doc["universities"][uid]["missing_since"]
        doc["universities"][uid]["missing_since"] = {url: _iso(hours) for url in missing}
        path.write_text(json.dumps(doc), encoding="utf-8")


class TestRemovalConfirmation(_PortalTestCase):
    URL = "https://art.example/jobs/lab"

    def test_posting_is_removed_only_after_a_second_later_crawl_misses_it(self) -> None:
        stage = self.stage(_uni("art"), _published("art", self.URL, "Media Lab Technician"))
        stage.pages["https://art.example/jobs/"] = _job_list(("other", "Library Assistant Role"))

        first = stage.run()
        self.assertEqual([c["removed_urls"] for c in first["changed_universities"]], [[]])
        kept = self.publish(stage)
        self.assertIn(self.URL, kept)
        self.assertLess(kept[self.URL]["last_seen"], _iso(10), "an unseen posting must not look freshly seen")

        # A manual re-run minutes later sees the same glitch, so it proves nothing
        self.assertEqual([u for c in stage.run()["changed_universities"] for u in c["removed_urls"]], [])

        self.backdate_missing(stage, "art", hours=24)
        later = stage.run()
        self.assertEqual([u for c in later["changed_universities"] for u in c["removed_urls"]], [self.URL])
        self.assertNotIn(self.URL, self.publish(stage))

    def test_reappearing_posting_starts_over(self) -> None:
        stage = self.stage(_uni("art"), _published("art", self.URL, "Media Lab Technician"))
        stage.pages["https://art.example/jobs/"] = _job_list(("other", "Library Assistant Role"))
        stage.run()
        self.backdate_missing(stage, "art", hours=24)
        stage.pages["https://art.example/jobs/"] = _job_list(("lab", "Media Lab Technician"))
        stage.run()
        self.assertEqual(self.pending(stage, "art")["missing_since"], {})

    def test_failed_crawl_neither_confirms_nor_forgets_a_pending_removal(self) -> None:
        stage = self.stage(_uni("art"), _published("art", self.URL, "Media Lab Technician"))
        stage.pages["https://art.example/jobs/"] = _job_list(("other", "Library Assistant Role"))
        stage.run()
        self.backdate_missing(stage, "art", hours=24)
        del stage.pages["https://art.example/jobs/"]
        outage = stage.run()
        self.assertEqual(outage["changed_universities"], [])
        self.assertEqual(list(self.pending(stage, "art")["missing_since"]), [self.URL])
        self.assertIn(self.URL, self.publish(stage))

    def test_unlisted_posting_past_its_deadline_is_removed_at_once(self) -> None:
        stage = self.stage(_uni("art"), _published("art", self.URL, "Media Lab Technician", deadline="2026-01-31"))
        stage.pages["https://art.example/jobs/"] = _job_list(("other", "Library Assistant Role"))
        self.assertEqual(stage.run()["changed_universities"][0]["removed_urls"], [self.URL])

    def test_unreadable_portal_keeps_postings_for_two_weeks(self) -> None:
        recent, stale = "https://art.example/jobs/recent", "https://art.example/jobs/stale"
        stage = self.stage(
            _uni("art"),
            _published("art", recent, "Sound Studio Lead", last_seen=_iso(24 * 10)),
            _published("art", stale, "Stage Technician", last_seen=_iso(24 * 15)),
        )
        stage.run()
        self.assertEqual(list(self.publish(stage)), [recent])

    def test_failed_extra_page_does_not_close_its_postings(self) -> None:
        uni = {**_uni("art"), "extra_urls": ["https://blocked.example/jobs/"]}
        stage = self.stage(uni, _published("art", self.URL, "Media Lab Technician"))
        stage.pages["https://art.example/jobs/"] = _job_list(("other", "Library Assistant Role"))
        stage.run()
        pending = self.pending(stage, "art")
        self.assertFalse(pending["listing_complete"])
        self.assertEqual(pending["missing_since"], {})
        self.assertEqual(pending["status"], "fallback_url_used")

    def test_bot_challenge_on_extra_page_marks_listing_incomplete(self) -> None:
        extra = "https://art.example/extra-jobs/"
        uni = {**_uni("art"), "extra_urls": [extra]}
        stage = self.stage(uni, _published("art", self.URL, "Media Lab Technician"))
        stage.pages["https://art.example/jobs/"] = _job_list(("other", "Library Assistant Role"))
        stage.pages[extra] = "<html><body>Just a moment... Checking your browser</body></html>"
        stage.run()
        pending = self.pending(stage, "art")
        self.assertFalse(pending["listing_complete"])
        self.assertEqual(pending["missing_since"], {})
        self.assertEqual(pending["status"], "fallback_url_used")
        self.assertIn("anti-bot", pending["note"])


class TestDroppedPostings(_PortalTestCase):
    """Accepted postings that an earlier crawl removed although they were still open."""

    OTHER = _published("art", "https://art.example/jobs/other", "Library Assistant Role")

    def _accepted(self, stage: _StageA, decision: str = "matched") -> None:
        """Let Stage A and the agent accept the Media Lab posting."""
        stage.pages["https://art.example/jobs/"] = _job_list(("lab", "Media Lab Technician"))
        stage.decide_all(stage.run())
        ledger = json.loads((stage.state / "seen_ledger.json").read_text(encoding="utf-8"))
        for entry in ledger["entries"].values():
            entry["decision"] = decision
        stage.write_state("seen_ledger.json", ledger)

    def _offered(self, stage: _StageA) -> list[str]:
        return [i["title"] for items in _full_text(stage.run()).values() for i in items]

    def test_dropped_posting_is_offered_again_until_it_is_published(self) -> None:
        stage = self.stage(_uni("art"), self.OTHER)
        self._accepted(stage)
        self.assertEqual(self._offered(stage), ["Media Lab Technician"])
        lab = _published("art", "https://art.example/jobs/lab", "Media Lab Technician")
        stage.published.write_text(json.dumps({"jobs": [self.OTHER, lab]}), encoding="utf-8")
        self.assertEqual(self._offered(stage), [])

    def test_posting_published_for_another_university_is_not_offered_daily(self) -> None:
        shared = _published("partner", "https://art.example/jobs/lab", "Media Lab Technician")
        stage = self.stage(_uni("art"), self.OTHER)
        self._accepted(stage)
        stage.published.write_text(json.dumps({"jobs": [self.OTHER, shared]}), encoding="utf-8")
        self.assertEqual(self._offered(stage), [])

    def test_rejected_postings_and_a_missing_jobs_file_trigger_nothing(self) -> None:
        stage = self.stage(_uni("art"), self.OTHER)
        self._accepted(stage, decision="rejected")
        self.assertEqual(self._offered(stage), [])
        self._accepted(stage)
        stage.published.unlink()
        self.assertEqual(self._offered(stage), [])


class TestAtsOutage(_PortalTestCase):
    """The Aalto case: Workday fails, and the careers page shows only part of the same jobs."""

    def _uni(self) -> dict[str, Any]:
        uni = _uni("nordic", context_required=True, extra_domains=("myworkdayjobs.com",))
        return {**uni, "workday_url": WORKDAY_BASE}

    def test_outage_keeps_workday_postings_and_does_not_offer_them_twice(self) -> None:
        design, lab = f"{WORKDAY_BASE}/job/Espoo/Design", f"{WORKDAY_BASE}/job/Espoo/Lab"
        stage = self.stage(
            self._uni(),
            _published("nordic", design, "Professor in Furniture Design"),
            _published("nordic", lab, "Media Lab Engineer"),
        )
        stage.pages["https://nordic.example/jobs/"] = _job_list(
            ("design", "Professor in Furniture Design"), ("craft", "Doctoral Researcher in AI and Craft")
        )
        transport, _ = _workday_board([], failing=True)
        diff = stage.run(workday_transport=transport)

        pending = self.pending(stage, "nordic")
        self.assertEqual(pending["status"], "fallback_url_used")
        self.assertIn("HTTP 429", pending["note"])
        # New postings on the careers page still reach triage; known ones are recognised by title
        self.assertEqual([i["title"] for i in _full_text(diff)["nordic"]], ["Doctoral Researcher in AI and Craft"])
        self.assertEqual(diff["changed_universities"][0]["removed_urls"], [])
        live = self.publish(stage)
        self.assertEqual(set(live), {design, lab})
        self.assertGreater(live[design]["last_seen"], live[lab]["last_seen"])

    def test_outage_without_readable_page_is_reported_as_an_error(self) -> None:
        stage = self.stage(self._uni())
        stage.pages["https://nordic.example/jobs/"] = "<html><body><main>Open positions</main></body></html>"
        transport, _ = _workday_board([], failing=True)
        diff = stage.run(workday_transport=transport)
        self.assertEqual([b["status"] for b in diff["broken_or_suspicious"]], ["http_error"])

    def test_partial_outage_does_not_mark_unchanged_or_wipe_snapshot_hashes(self) -> None:
        design, lab = f"{WORKDAY_BASE}/job/Espoo/Design", f"{WORKDAY_BASE}/job/Espoo/Lab"
        stage = self.stage(
            self._uni(),
            _published("nordic", design, "Professor in Furniture Design"),
            _published("nordic", lab, "Media Lab Engineer"),
        )
        stage.write_state(
            "site_snapshots.json",
            {"universities": {"nordic": {"url_hashes": {design: "hash-d", lab: "hash-l"}}}},
        )
        stage.pages["https://nordic.example/jobs/"] = _job_list(("design", "Professor in Furniture Design"))
        transport, _ = _workday_board([], failing=True)
        diff = stage.run(workday_transport=transport)
        self.assertNotIn("nordic", diff["unchanged_ids"])
        self.publish(stage)
        snaps = json.loads((stage.state / "site_snapshots.json").read_text(encoding="utf-8"))
        self.assertEqual(snaps["universities"]["nordic"]["url_hashes"], {design: "hash-d", lab: "hash-l"})

    def test_same_title_on_the_same_host_is_a_different_posting(self) -> None:
        title = "Wissenschaftliche*r Mitarbeiter*in (m/w/d)"
        old, new = "https://jobs.example/posting/1", "https://jobs.example/posting/2"
        candidate = RawJob(university_id="art", title=title, url=new)
        self.assertEqual(_find_aliases([candidate], {old: {"title": title}}, set()), {})
        elsewhere = RawJob(university_id="art", title=title, url="https://other.example/posting/2")
        self.assertEqual(_find_aliases([elsewhere], {old: {"title": title}}, set()), {elsewhere.url: old})
        # Already decided under its own URL, yet it still proves that the published twin is open
        self.assertEqual(_find_aliases([elsewhere], {old: {"title": title}}, {elsewhere.url}), {elsewhere.url: old})
        self.assertEqual(_find_aliases([elsewhere], {}, {elsewhere.url}), {})
        # Two current postings share the title, so neither can be identified
        twin = RawJob(university_id="art", title=title, url="https://other.example/posting/3")
        self.assertEqual(_find_aliases([elsewhere, twin], {old: {"title": title}}, set()), {})


class TestJobbnorgeSwitch(_PortalTestCase):
    def test_switching_to_the_api_keeps_published_and_decided_postings(self) -> None:
        old = "https://www.jobbnorge.no/en/available-jobs/job/{}/phd-candidate"
        new = "https://www.jobbnorge.no/ledige-stillinger/stilling/{}"
        uni = {**_uni("ntnu", context_required=True), "allowed_domains": ["jobbnorge.no"]}
        uni["jobs_url"] = "https://publicapi.jobbnorge.no/v2/Jobs?employer=688"
        stage = self.stage(uni, _published("ntnu", old.format(1001), "PhD in Sound"))
        entry = {"university_id": "ntnu", "index_hash": "x", "content_hash": "x", "decided_at": _iso(48)}
        stage.write_state("seen_ledger.json", {"entries": {
            "a": {**entry, "url": old.format(1001), "decision": "matched"},
            "b": {**entry, "url": old.format(1002), "decision": "rejected"},
            "c": {**entry, "url": old.format(1003), "decision": "needs_detail_fetch", "needs_detail_fetch": True},
        }})
        feed = [{"title": f"Design role {n}", "link": new.format(n), "deadline": "31.01.2027"} for n in (1001, 1002, 1003, 1004)]
        stage.pages[uni["jobs_url"]] = json.dumps(feed)
        stage.content_types[uni["jobs_url"]] = "application/json"

        diff = stage.run()
        self.assertEqual({i["url"] for i in _full_text(diff)["ntnu"]}, {new.format(1003), new.format(1004)})
        live = self.publish(stage)
        self.assertEqual(list(live), [old.format(1001)])
        self.assertGreater(live[old.format(1001)]["last_seen"], _iso(1))


class TestWorkdayPaging(_PortalTestCase):
    UNI = {"id": "nordic", "allowed_domains": ["myworkdayjobs.com"], "context_required": True}

    def _list(self, transport: httpx.MockTransport, pages: int = 10) -> tuple[list[RawJob], list[str]]:
        errors: list[str] = []
        jobs = extract_jobs_from_workday(WORKDAY_SITE, self.UNI, transport=transport, max_pages_per_term=pages, errors=errors)
        return jobs, errors

    def test_all_pages_are_read_and_make_search_terms_unnecessary(self) -> None:
        transport, calls = _workday_board([f"Role {i}" for i in range(75)])
        jobs, errors = self._list(transport)
        self.assertEqual((len(jobs), errors), (75, []))
        self.assertEqual(calls, [("", 0), ("", 20), ("", 40), ("", 60)])

    def test_listing_beyond_the_page_cap_is_incomplete(self) -> None:
        transport, calls = _workday_board([f"Role {i}" for i in range(75)])
        _, errors = self._list(transport, pages=2)
        self.assertEqual(errors, ["Workday: only the first 40 of 75 postings listed"])
        self.assertIn(("design", 0), calls)

    def test_failing_board_is_retried_reported_and_then_left_alone(self) -> None:
        transport, calls = _workday_board([], failing=True)
        jobs, errors = self._list(transport)
        self.assertEqual((jobs, errors), ([], ["Workday: HTTP 429"]))
        self.assertEqual(len(calls), 6)  # three requests, each repeated once

    def test_empty_board_is_not_an_error(self) -> None:
        transport, calls = _workday_board([])
        self.assertEqual(self._list(transport), ([], []))
        self.assertEqual(calls, [("", 0)])

    def test_premature_empty_page_before_total_is_reported_as_incomplete(self) -> None:
        calls: list[tuple[str, int]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            calls.append((body["searchText"], body["offset"]))
            if body["searchText"] == "" and body["offset"] == 0:
                postings = [{"title": f"Role {i}", "externalPath": f"/job/Espoo/R-{i}"} for i in range(20)]
                return httpx.Response(200, json={"total": 45, "jobPostings": postings})
            return httpx.Response(200, json={"total": 0, "jobPostings": []})

        jobs, errors = self._list(httpx.MockTransport(handler))
        self.assertEqual(len(jobs), 20)
        self.assertEqual(errors, ["Workday: only 20 of 45 postings listed"])
        self.assertIn(("design", 0), calls)


class TestBiteErrors(_PortalTestCase):
    # The real API omits jobPostings when a board is empty
    EMPTY_BOARD = {"fields": {}, "page": {"offset": 0, "total": 0}}

    def _errors(self, widget: int, search: int, payload: dict[str, Any] = EMPTY_BOARD) -> list[str]:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "cs-assets.b-ite.com":
                return httpx.Response(widget, text=json.dumps({"key": "a" * 40}))
            return httpx.Response(search, json=payload)

        errors: list[str] = []
        uni = {"id": "art", "allowed_domains": ["art.example"]}
        extract_jobs_from_bite([("art", "main")], uni, transport=httpx.MockTransport(handler), errors=errors)
        return errors

    def test_outages_are_reported_but_empty_or_retired_widgets_are_not(self) -> None:
        self.assertEqual(self._errors(200, 200), [])
        self.assertEqual(self._errors(404, 200), [])
        self.assertEqual(self._errors(503, 200), ["BITE widget: HTTP 503"])
        self.assertEqual(self._errors(200, 500), ["BITE search: HTTP 500"])
        self.assertEqual(self._errors(200, 200, {"error": "x"}), ["BITE search: unexpected response"])
        partial = {"jobPostings": [{}], "page": {"offset": 0, "total": 3}}
        self.assertEqual(self._errors(200, 200, partial), ["BITE search: only 1 of 3 postings listed"])

    def test_closed_posting_on_an_emptied_board_is_not_held_as_an_outage(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "cs-assets.b-ite.com":
                return httpx.Response(200, text=json.dumps({"key": "a" * 40}))
            return httpx.Response(200, json=self.EMPTY_BOARD)

        closed = "https://art.example/jobs/lab"
        shell = '<html><body><div id="root"></div><div data-bite-jobs-api-listing="art:main"></div></body></html>'
        for page in (shell, None):  # a page rendered by the widget, and one that blocks the crawler
            with self.subTest(page=page), tempfile.TemporaryDirectory() as tmp:
                self.root = Path(tmp)
                uni = {**_uni("art"), "bite_listings": ["art:main"]}
                stage = self.stage(uni, _published("art", closed, "Media Lab Technician"))
                if page:
                    stage.pages["https://art.example/jobs/"] = page
                for _ in range(2):
                    stage.run(bite_transport=httpx.MockTransport(handler))
                    self.assertIn(closed, self.publish(stage))
                    self.backdate_missing(stage, "art", hours=24)
                self.assertEqual(self.pending(stage, "art")["status"], "zero_jobs")
                stage.run(bite_transport=httpx.MockTransport(handler))
                self.assertNotIn(closed, self.publish(stage))

    def test_partial_bite_fallback_reports_error_status_and_note(self) -> None:
        def partial_handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "cs-assets.b-ite.com":
                return httpx.Response(200, text=json.dumps({"key": "a" * 40}))
            return httpx.Response(
                200,
                json={
                    "jobPostings": [{"title": "Media Lab Lead (m/w/d)", "url": "https://art.example/jobs/lead"}],
                    "page": {"offset": 0, "total": 3},
                },
            )

        uni = {**_uni("art"), "bite_listings": ["art:main"]}
        stage = self.stage(uni)
        stage.run(bite_transport=httpx.MockTransport(partial_handler))
        pending = self.pending(stage, "art")
        self.assertFalse(pending["listing_complete"])
        self.assertEqual(pending["status"], "fallback_url_used")
        self.assertIn("only 1 of 3 postings listed", pending["note"])

        def failing_handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "cs-assets.b-ite.com":
                return httpx.Response(200, text=json.dumps({"key": "a" * 40}))
            return httpx.Response(500)

        stage.run(bite_transport=httpx.MockTransport(failing_handler))
        failed = self.pending(stage, "art")
        self.assertEqual(failed["status"], "http_error")
        self.assertIn("BITE search: HTTP 500", failed["note"])


class TestJobListInNavigation(_PortalTestCase):
    def test_nav_is_kept_only_when_it_lists_job_postings(self) -> None:
        host = "recruitingapp-5457.de.umantis.com"
        job = f"https://{host}/Vacancies/1361/Description/1?lang=ger"
        stage = self.stage(_uni("hfu", extra_domains=(host,)))
        stage.pages["https://hfu.example/jobs/"] = (
            '<html><body><main><nav><a href="/campus">Campus und Anfahrt</a></nav>'
            f'<nav><ul><li><h2>Grafikgestaltung (m/w/d)</h2><a href="{job}">Grafikgestaltung (m/w/d)</a></li></ul></nav>'
            "</main></body></html>"
        )
        self.assertEqual([i["url"] for i in _full_text(stage.run())["hfu"]], [job])

    def test_fallback_html_extractor_also_keeps_nav_job_list(self) -> None:
        host = "recruitingapp-5457.de.umantis.com"
        job = f"https://{host}/Vacancies/1361/Description/1?lang=ger"
        html = (
            '<html><body><main><nav><a href="/campus">Campus und Anfahrt</a></nav>'
            f'<nav><ul><li><h2>Grafikgestaltung (m/w/d)</h2><a href="{job}">Grafikgestaltung (m/w/d)</a></li></ul></nav>'
            "</main></body></html>"
        )
        jobs = extract_jobs_from_html(html, "https://hfu.example/jobs/", _uni("hfu", extra_domains=(host,)))
        self.assertEqual([j.url for j in jobs], [job])


class TestJobSitemap(_PortalTestCase):
    def test_sitemap_lists_each_job_once_and_takes_the_title_from_the_posting(self) -> None:
        base = "https://jobs.example/york/"
        slug = "?jobsitemap=technicianmechatronics-{}-canada-job-114900"
        keele, glendon = base + slug.format("keelecampus"), base + slug.format("glendon")
        uni = {**_uni("york", context_required=True), "allowed_domains": ["jobs.example"], "jobs_url": base + "sitemap.xml"}
        stage = self.stage(uni)
        locs = "".join(f"<url><loc>{u}</loc></url>" for u in (keele, glendon, base + "about"))
        xmlns = "http://www.sitemaps.org/schemas/sitemap/0.9"
        stage.pages[uni["jobs_url"]] = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="{xmlns}">{locs}</urlset>'
        stage.pages[keele] = "<html><body><h1>Technician - Mechatronics</h1><p>Runs the robotics workshop.</p></body></html>"
        stage.content_types[uni["jobs_url"]] = "text/xml"

        items = _full_text(stage.run())["york"]
        self.assertEqual([(i["url"], i["title"]) for i in items], [(keele, "Technician - Mechatronics")])
        self.assertIn("robotics workshop", items[0]["text"])
        stage.decide_all(stage.run())
        self.assertEqual(stage.run()["unchanged_ids"], ["york"])

    def test_switching_campus_order_in_sitemap_keeps_published_job_without_re_triage(self) -> None:
        base = "https://jobs.example/york/"
        slug = "?jobsitemap=technicianmechatronics-{}-canada-job-114900"
        keele, glendon = base + slug.format("keelecampus"), base + slug.format("glendon")
        uni = {**_uni("york", context_required=True), "allowed_domains": ["jobs.example"], "jobs_url": base + "sitemap.xml"}
        stage = self.stage(uni, _published("york", keele, "Technician - Mechatronics"))
        xmlns = "http://www.sitemaps.org/schemas/sitemap/0.9"
        stage.pages[uni["jobs_url"]] = (
            f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="{xmlns}">'
            f"<url><loc>{glendon}</loc></url><url><loc>{keele}</loc></url></urlset>"
        )
        stage.pages[glendon] = "<html><body><h1>Technician - Mechatronics</h1><p>Runs the robotics workshop.</p></body></html>"
        stage.content_types[uni["jobs_url"]] = "text/xml"

        diff = stage.run()
        self.assertEqual(_full_text(diff), {})
        live = self.publish(stage)
        self.assertEqual(list(live), [keele])
        self.assertGreater(live[keele]["last_seen"], _iso(1))

        with SafeFetcher(min_interval=0, transport=httpx.MockTransport(stage._serve)) as fetcher:
            fallback_jobs, _, status, _ = scrape_university(uni, fetcher)
        self.assertEqual(status, "ok")
        self.assertEqual([(j.url, j.title) for j in fallback_jobs], [(glendon, "Technician - Mechatronics")])


if __name__ == "__main__":
    unittest.main()

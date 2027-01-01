"""Offline regression tests for the Stage-A triage queue.

Covers fair slot sharing between universities, stable change detection and detail fetches for
BITE/Workday postings, and anti-bot challenge pages being mistaken for "zero open jobs".
"""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from scraper import diff_monitor
from scraper.adapters.html_list import scrape_university
from scraper.fetch import SafeFetcher
from scraper.publish_agent_run import publish_agent_run

REPO_ROOT = Path(__file__).resolve().parent.parent
BITE_KEY = "140bf5d67661d5eb44d541b3542ae8dd051262aa"
CHALLENGE_HTML = (
    "<html><head><title>Bitte warten</title></head><body><main>"
    "<p>Bitte warten Sie, während Ihre Anfrage geprüft wird …</p></main></body></html>"
)


def _uni(uid: str, *, context_required: bool = False, extra_domains: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "id": uid,
        "name": uid.upper(),
        "short_name": uid,
        "country": "DE",
        "tier": "public_art_uni",
        "context_required": context_required,
        "jobs_url": f"https://{uid}.example/jobs/",
        "allowed_domains": [f"{uid}.example", *extra_domains],
    }


def _job_list(*jobs: tuple[str, str]) -> str:
    links = "".join(f'<li><a href="/jobs/{slug}">{title}</a></li>' for slug, title in jobs)
    return f"<html><body><main><ul>{links}</ul></main></body></html>"


class _StageA:
    """Runs the diff monitor repeatedly against one state directory and mocked portals."""

    def __init__(self, root: Path, unis: list[dict[str, Any]]) -> None:
        self.root = root
        self.state = root / "state"
        self.published = root / "published" / "data" / "jobs.json"
        self.config = root / "unis.json"  # JSON is valid YAML
        self.config.write_text(json.dumps({"universities": unis}), encoding="utf-8")
        self.pages: dict[str, str] = {}
        self.content_types: dict[str, str] = {}  # per URL, default text/html

    def _serve(self, request: httpx.Request) -> httpx.Response:
        html = self.pages.get(str(request.url))
        if html is None:
            return httpx.Response(404)
        content_type = self.content_types.get(str(request.url), "text/html")
        return httpx.Response(200, headers={"Content-Type": content_type}, text=html)

    def run(self, **kwargs: Any) -> dict[str, Any]:
        with SafeFetcher(min_interval=0, transport=httpx.MockTransport(self._serve)) as fetcher:
            return diff_monitor.run_diff_monitor(
                config_path=self.config,
                taxonomy_path=REPO_ROOT / "config" / "taxonomy.yaml",
                state_dir=self.state,
                published_jobs_path=self.published,
                fetcher=fetcher,
                **kwargs,
            )

    def decide_all(self, diff: dict[str, Any], decision: str = "rejected") -> None:
        """Record an agent decision for every offered item and publish the run."""
        decisions = [
            {"job_id": item["job_id"], "decision": decision, "reason": "test"}
            for ch in diff["changed_universities"]
            for item in ch["full_text_items"] + ch["title_only_items"]
        ]
        self.write_state("agent_decisions.json", {"monitored_decisions": decisions})
        publish_agent_run(self.root)

    def write_state(self, name: str, doc: dict[str, Any]) -> None:
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / name).write_text(json.dumps(doc), encoding="utf-8")


def _full_text(diff: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    return {c["university_id"]: c["full_text_items"] for c in diff["changed_universities"] if c["full_text_items"]}


class TestTriageSlots(unittest.TestCase):
    def test_allocate_slots_is_fair_capped_and_honours_reservations(self) -> None:
        allocate = diff_monitor._allocate_slots
        self.assertEqual(allocate([30, 2, 1], 6), [3, 2, 1])
        self.assertEqual(allocate([5, 5, 5], 2), [1, 1, 0])
        self.assertEqual(allocate([30, 1], 60, per_uni=15), [15, 1])
        self.assertEqual(allocate([5, 5], 3, reserved=[0, 3]), [0, 3])
        self.assertEqual(allocate([], 10), [])

    def test_large_board_cannot_starve_multi_faculty_university(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = _StageA(Path(tmp), [_uni("aaa-art"), _uni("zzz-multi", context_required=True)])
            stage.pages["https://aaa-art.example/jobs/"] = _job_list(
                *((f"r{i:02}", f"Open Position Number {i:02}") for i in range(40))
            )
            stage.pages["https://zzz-multi.example/jobs/"] = _job_list(("media-lab", "Media Lab Technician"))
            diff = stage.run(max_bucket_a=10)

            served = _full_text(diff)
            self.assertEqual([i["title"] for i in served["zzz-multi"]], ["Media Lab Technician"])
            self.assertEqual(len(served["aaa-art"]), 9)
            self.assertEqual(diff["deferred_uni_ids"], ["aaa-art"])

    def test_longest_waiting_university_is_served_first_on_the_next_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = _StageA(Path(tmp), [_uni("aaa-art"), _uni("zzz-multi", context_required=True)])
            stage.pages["https://aaa-art.example/jobs/"] = _job_list(("one", "Studio Position One"))
            stage.pages["https://zzz-multi.example/jobs/"] = _job_list(("media-lab", "Media Lab Technician"))
            first = stage.run(max_bucket_a=1)
            self.assertEqual(list(_full_text(first)), ["aaa-art"])
            self.assertEqual(first["deferred_uni_ids"], ["zzz-multi"])
            stage.decide_all(first)

            # A new posting at the first university must not push the waiting one back again
            stage.pages["https://aaa-art.example/jobs/"] = _job_list(("two", "Studio Position Two"))
            second = stage.run(max_bucket_a=1)
            self.assertEqual(list(_full_text(second)), ["zzz-multi"])

    def test_full_text_hint_ignores_tokens_inside_unrelated_words(self) -> None:
        hint = diff_monitor._BUCKET_A_BROAD_HINT_RE
        for title in (
            "Payroll Officer, Department of Nursing",
            "Warehouse Assistant, part-time",
            "Sekretariat Rechtswissenschaft",
            "PhD in Marine Biology",
            "Aushilfe im Zeitraum Mai bis Juni",
            "Buchhaltung mit Pflichtpraktikum, zum Beispiel Steuern",
            "Nurse, immediately available, collaborative team",
        ):
            self.assertIsNone(hint.search(title), title)
        for title in (
            "Artist in Residence",
            "Lecturer in Fine Arts",
            "Artificial Intelligence Engineer",
            "AR/VR Developer",
            "XR Specialist",
            "Leitung Medienlabor",
            "Laboringenieur*in",
            "Laboratory Manager",
            "Lichtdesign und Bühne",
            "Referent*in Kunstvermittlung",
            "Spieleentwicklung",
            "Game Designer",
            "Raumgestaltung",
            "Sound Engineer",
            "FabLab Coordinator",
        ):
            self.assertIsNotNone(hint.search(title), title)


class TestAtsPostings(unittest.TestCase):
    BITE_URL = "https://art.example/jobposting/abc1234567890"

    def _bite_stage(self, tmp: str) -> _StageA:
        stage = _StageA(Path(tmp), [_uni("art", extra_domains=("b-ite.com",))])
        stage.pages["https://art.example/jobs/"] = (
            '<html><body><main><div data-bite-jobs-api-listing="art:main"></div></main></body></html>'
        )
        return stage

    def _bite_api(self, description: str = "") -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "cs-assets.b-ite.com":
                return httpx.Response(200, text=json.dumps({"key": BITE_KEY}))
            if request.url.host == "jobs.b-ite.com":
                posting = {"title": "Tonmeister/in (m/w/d)", "url": self.BITE_URL, "description": description}
                return httpx.Response(200, json={"jobPostings": [posting]})
            if str(request.url) == f"{self.BITE_URL}/raw":
                return httpx.Response(200, text=f"<body>{'Tonstudio und Mischung. ' * 40}</body>")
            return httpx.Response(404)

        return httpx.MockTransport(handler)

    def test_decided_bite_posting_is_not_queued_again(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = self._bite_stage(tmp)
            first = stage.run(bite_transport=self._bite_api())
            self.assertIn("Tonstudio", _full_text(first)["art"][0]["text"])
            stage.decide_all(first)

            second = stage.run(bite_transport=self._bite_api())
            self.assertEqual(_full_text(second), {})
            self.assertEqual(second["unchanged_ids"], ["art"])

            # A real change to the listing is still picked up, and arrives with its full body
            third = stage.run(bite_transport=self._bite_api(description="Jetzt unbefristet"))
            self.assertIn("Tonstudio", _full_text(third)["art"][0]["text"])

    def test_detail_request_for_bite_posting_delivers_the_full_body(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = self._bite_stage(tmp)
            stage.decide_all(stage.run(bite_transport=self._bite_api()), decision="needs_detail_fetch")
            diff = stage.run(bite_transport=self._bite_api())
            self.assertIn("Tonstudio", _full_text(diff)["art"][0]["text"])

    def test_workday_posting_age_is_ignored_and_detail_requests_work(self) -> None:
        def api(posted: str) -> httpx.MockTransport:
            def handler(request: httpx.Request) -> httpx.Response:
                if request.method == "POST":
                    posting = {
                        "title": "Media Lab Master",
                        "externalPath": "/job/Espoo/Media-Lab-Master_R1",
                        "locationsText": "Espoo",
                        "postedOn": posted,
                    }
                    return httpx.Response(200, json={"total": 1, "jobPostings": [posting]})
                if request.url.path == "/wday/cxs/uni/careers/job/Espoo/Media-Lab-Master_R1":
                    body = "<p>" + "Runs the sensor lab. " * 30 + "</p>"
                    return httpx.Response(200, json={"jobPostingInfo": {"jobDescription": body}})
                return httpx.Response(404)

            return httpx.MockTransport(handler)

        with tempfile.TemporaryDirectory() as tmp:
            uni = _uni("nordic", extra_domains=("myworkdayjobs.com",))
            uni["workday_url"] = "https://uni.wd3.myworkdayjobs.com/careers"
            stage = _StageA(Path(tmp), [uni])
            stage.pages["https://nordic.example/jobs/"] = "<html><body><main>Open positions</main></body></html>"

            first = stage.run(workday_transport=api("Posted Today"))
            self.assertIn("sensor lab", _full_text(first)["nordic"][0]["text"])
            stage.decide_all(first, decision="needs_detail_fetch")

            second = stage.run(workday_transport=api("Posted Yesterday"))
            self.assertIn("sensor lab", _full_text(second)["nordic"][0]["text"])
            stage.decide_all(second)

            third = stage.run(workday_transport=api("Posted 2 Days Ago"))
            self.assertEqual(_full_text(third), {})


class TestBotChallenge(unittest.TestCase):
    def test_challenge_page_is_a_fetch_error_and_keeps_published_jobs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = _StageA(Path(tmp), [_uni("art")])
            stage.pages["https://art.example/jobs/"] = CHALLENGE_HTML
            seen = (datetime.now(timezone.utc) - timedelta(hours=20)).isoformat()
            job = {
                "job_id": "j1",
                "university_id": "art",
                "title": "Medienlabor",
                "url": "https://art.example/jobs/1",
                "status_tier": "matched",
                "source": "monitored",
                "first_seen": seen,
                "last_seen": seen,
            }
            stage.published.parent.mkdir(parents=True)
            stage.published.write_text(json.dumps({"schema_version": 5, "jobs": [job]}), encoding="utf-8")
            # Third blocked day in a row: the short grace for sudden zero-job pages has run out
            stage.write_state("site_snapshots.json", {"universities": {"art": {"zero_streak": 2}}})

            diff = stage.run()
            self.assertEqual([b["status"] for b in diff["broken_or_suspicious"]], ["http_error"])
            self.assertIn("anti-bot", diff["broken_or_suspicious"][0]["note"])
            self.assertEqual(diff["changed_universities"], [])
            self.assertEqual(diff["unchanged_ids"], [])

            publish_agent_run(stage.root)
            published = json.loads(stage.published.read_text(encoding="utf-8"))["jobs"]
            self.assertEqual([j["job_id"] for j in published], ["j1"])

    def test_deterministic_fallback_also_reports_challenge_as_error(self) -> None:
        transport = httpx.MockTransport(
            lambda request: httpx.Response(200, headers={"Content-Type": "text/html"}, text=CHALLENGE_HTML)
        )
        with SafeFetcher(min_interval=0, respect_robots=False, transport=transport) as fetcher:
            jobs, _url, status, note = scrape_university(_uni("art"), fetcher)
        self.assertEqual((jobs, status), ([], "http_error"))
        self.assertIn("anti-bot", note)

    def test_real_page_quoting_a_challenge_phrase_is_not_flagged(self) -> None:
        from scraper.adapters.html_list import is_bot_challenge_page

        self.assertTrue(is_bot_challenge_page(CHALLENGE_HTML))
        self.assertTrue(is_bot_challenge_page("<title>Just a moment...</title><body></body>"))
        article = "Wir erklären Meldungen wie 'Just a moment...' auf unserer Website. " * 30
        self.assertFalse(is_bot_challenge_page(f"<body><main>{article}</main></body>"))
        self.assertFalse(is_bot_challenge_page("<body><main>Derzeit keine offenen Stellen.</main></body>"))


if __name__ == "__main__":
    unittest.main()

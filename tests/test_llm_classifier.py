"""Tests for the hybrid GitHub Models classifier, prompt-injection sanitization, caching, and fallbacks."""

from __future__ import annotations

import json
import unittest

import httpx

from scraper.llm_classifier import GitHubModelsClassifier, apply_cached_llm, sanitize_summary
from scraper.models import ScoredJob


def _sample_job(det_score: int = 4) -> ScoredJob:
    return ScoredJob(
        job_id="abc1234567890def",
        content_hash="hash001122334455",
        university_id="hfg-karlsruhe",
        university_name="Staatliche Hochschule für Gestaltung Karlsruhe",
        university_short="HfG Karlsruhe",
        country="DE",
        city="Karlsruhe",
        state="Baden-Württemberg",
        tier="public_art_uni",
        title="Werkstattleitung Elektronik & Interaktive Medien (m/w/d)",
        url="https://hfg-karlsruhe.de/hochschule/offene-stellen/elektronik/",
        snippet="Betreuung des Elektroniklabors und von Medienkunst-Projekten.",
        det_score=det_score,
        categories=["electronics_workshops"],
        matched_keywords=["werkstattleitung", "elektronik"],
        role_type="workshop_lab",
        status_tier="matched",
    )


class TestGitHubModelsClassifier(unittest.TestCase):
    def test_successful_classification_and_html_sanitization(self) -> None:
        captured_headers: dict[str, str] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured_headers.update(dict(request.headers))
            payload = {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps({
                                "relevant": True,
                                "confidence": 92,
                                "categories": ["electronics_workshops", "creative_tech", "invalid_cat"],
                                "role_type": "workshop_lab",
                                "is_student_role": False,
                                "title_en": "<i>Workshop Lead</i> Electronics & Interactive Media (m/f/d)",
                                "summary_en": "<b>Workshop lead</b> for electronics & <script>x()</script> interactive media lab.",
                            })
                        }
                    }
                ]
            }
            return httpx.Response(200, json=payload)

        job = _sample_job()
        uni = {"name": job.university_name, "city": job.city, "tier": job.tier, "context_required": False}
        with GitHubModelsClassifier(
            token="ghp_test_token",
            min_interval=0,
            transport=httpx.MockTransport(handler),
        ) as clf:
            ok = clf.classify_job(job, uni)

        self.assertTrue(ok)
        self.assertEqual(captured_headers.get("authorization"), "Bearer ghp_test_token")
        self.assertTrue(job.llm_classified)
        self.assertTrue(job.llm_relevant)
        self.assertEqual(job.llm_confidence, 92)
        self.assertEqual(job.llm_categories, ["electronics_workshops", "creative_tech"])
        self.assertEqual(job.title_en, "Workshop Lead Electronics & Interactive Media (m/f/d)")
        self.assertNotIn("<", job.title_en)
        self.assertNotIn("<", job.summary_en)
        self.assertNotIn("<b>", job.summary_en)
        self.assertIn("Workshop lead", job.summary_en)
        self.assertEqual(job.status_tier, "matched")

    def test_graceful_fallback_on_rate_limit_429(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(429, json={"error": "rate_limit_exceeded"})

        job = _sample_job(det_score=4)
        uni = {"name": job.university_name, "city": job.city, "tier": job.tier, "context_required": False}
        with GitHubModelsClassifier(
            token="ghp_test_token",
            min_interval=0,
            transport=httpx.MockTransport(handler),
        ) as clf:
            ok = clf.classify_job(job, uni)
            self.assertFalse(ok)
            self.assertFalse(clf.active)
            self.assertIn("429", clf.disabled_reason or "")

        # Preserves Stage-1 deterministic matched status cleanly
        self.assertFalse(job.llm_classified)
        self.assertEqual(job.status_tier, "matched")

    def test_graceful_fallback_on_401_and_malformed_json(self) -> None:
        def handler_401(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, text="Unauthorized")

        job = _sample_job(det_score=3)
        uni = {"name": job.university_name, "city": job.city, "tier": job.tier, "context_required": False}
        with GitHubModelsClassifier(token="bad", min_interval=0, transport=httpx.MockTransport(handler_401)) as clf:
            self.assertFalse(clf.classify_job(job, uni))
            self.assertFalse(clf.active)
        self.assertEqual(job.status_tier, "matched")

        def handler_bad_json(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"choices": [{"message": {"content": "not valid json"}}]})

        job2 = _sample_job(det_score=3)
        with GitHubModelsClassifier(token="ok", min_interval=0, transport=httpx.MockTransport(handler_bad_json)) as clf:
            self.assertFalse(clf.classify_job(job2, uni))
        self.assertFalse(job2.llm_classified)
        self.assertEqual(job2.status_tier, "matched")

    def test_cache_reuse_skips_api_call(self) -> None:
        job = _sample_job(det_score=2)
        prev_record = {
            "job_id": job.job_id,
            "content_hash": job.content_hash,
            "llm_classified": True,
            "llm_relevant": True,
            "llm_confidence": 87,
            "llm_categories": ["electronics_workshops"],
            "role_type": "workshop_lab",
            "is_student_role": False,
            "title_en": "Workshop Lead Electronics & Interactive Media",
            "summary_en": "Cached English summary for electronics workshop lead.",
        }
        reused = apply_cached_llm(job, prev_record)
        self.assertTrue(reused)
        self.assertTrue(job.llm_classified)
        self.assertEqual(job.llm_confidence, 87)
        self.assertEqual(job.status_tier, "matched")
        self.assertEqual(job.title_en, "Workshop Lead Electronics & Interactive Media")
        self.assertEqual(job.summary_en, "Cached English summary for electronics workshop lead.")

        # Modified content_hash MUST NOT reuse stale cache
        job_changed = _sample_job(det_score=2)
        job_changed.content_hash = "different_hash"
        self.assertFalse(apply_cached_llm(job_changed, prev_record))

    def test_sanitize_summary_strips_control_and_tags(self) -> None:
        self.assertEqual(sanitize_summary("Hello <img src=x> \x00 world"), "Hello world")

    def test_fast_disables_on_retired_text_plain_ok_stub(self) -> None:
        def handler_retired(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, headers={"Content-Type": "text/plain"}, text="OK")

        job = _sample_job(det_score=4)
        uni = {"name": job.university_name, "city": job.city, "tier": job.tier, "context_required": False}
        with GitHubModelsClassifier(
            token="ghp_test",
            min_interval=0,
            transport=httpx.MockTransport(handler_retired),
        ) as clf:
            ok1 = clf.classify_job(job, uni)
            ok2 = clf.classify_job(job, uni)
            self.assertFalse(ok1)
            self.assertFalse(ok2)
            self.assertEqual(clf.calls_made, 1)
            self.assertFalse(clf.active)
            self.assertIn("retired", (clf.disabled_reason or "").lower())

    def test_classify_batch_processes_multiple_jobs_in_one_call_and_retries_429(self) -> None:
        attempts = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            attempts["n"] += 1
            if attempts["n"] == 1:
                return httpx.Response(429, json={"error": "rate_limit_exceeded"})
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps({
                                    "results": {
                                        "job_one": {
                                            "relevant": True,
                                            "confidence": 91,
                                            "categories": ["electronics_workshops"],
                                            "role_type": "workshop_lab",
                                            "is_student_role": False,
                                            "title_en": "Electronics Workshop Lead",
                                            "summary_en": "Leads the electronics workshop.",
                                        },
                                        "job_two": {
                                            "relevant": True,
                                            "confidence": 86,
                                            "categories": ["ai_in_art"],
                                            "role_type": "professorship",
                                            "is_student_role": False,
                                            "title_en": "Professorship in AI and Art",
                                            "summary_en": "Teaches AI in art and design.",
                                        },
                                    }
                                })
                            }
                        }
                    ]
                },
            )

        j1 = _sample_job(det_score=4)
        j1.job_id = "job_one"
        j2 = _sample_job(det_score=3)
        j2.job_id = "job_two"
        uni = {"name": j1.university_name, "city": j1.city, "tier": j1.tier, "context_required": False}

        with GitHubModelsClassifier(
            token="test_key",
            min_interval=0,
            retry_429_wait=0,
            transport=httpx.MockTransport(handler),
        ) as clf:
            count = clf.classify_batch([(j1, uni), (j2, uni)], batch_size=10)
            self.assertEqual(count, 2)
            self.assertEqual(attempts["n"], 2)
            self.assertTrue(clf.active)

        self.assertEqual(j1.title_en, "Electronics Workshop Lead")
        self.assertEqual(j2.title_en, "Professorship in AI and Art")
        self.assertEqual(j2.status_tier, "matched")


if __name__ == "__main__":
    unittest.main()

"""Unit tests for scraper.notify_discord."""

from __future__ import annotations

import datetime as dt
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from scraper import notify_discord


def _sample_job(
    job_id: str,
    title: str,
    url: str,
    *,
    fit_score: int | None = 75,
    llm_confidence: int = 85,
    country: str = "DE",
    uni: str = "ZKM Karlsruhe",
    role_type: str = "workshop_lab",
    deadline: str | None = "2027-03-01",
    fit_note: str = "Prototyping lab role; English working language.",
    source_type: str = "monitored",
) -> dict:
    return {
        "job_id": job_id,
        "title": title,
        "title_en": title,
        "url": url,
        "fit_score": fit_score,
        "fit_note": fit_note,
        "llm_confidence": llm_confidence,
        "country": country,
        "university_short": uni,
        "role_type": role_type,
        "deadline": deadline,
        "source_type": source_type,
        "categories": ["creative_tech"],
    }


class TestNotifyDiscord(unittest.TestCase):
    def test_webhook_url_validation(self) -> None:
        self.assertTrue(
            notify_discord.is_valid_discord_webhook_url(
                "https://discord.com/api/webhooks/123456789/abcdef_token"
            )
        )
        self.assertTrue(
            notify_discord.is_valid_discord_webhook_url(
                "https://discordapp.com/api/webhooks/123456789/abcdef"
            )
        )
        self.assertFalse(
            notify_discord.is_valid_discord_webhook_url(
                "http://discord.com/api/webhooks/123/abc"
            )
        )
        self.assertFalse(
            notify_discord.is_valid_discord_webhook_url(
                "https://evil.example/api/webhooks/123/abc"
            )
        )
        self.assertFalse(notify_discord.is_valid_discord_webhook_url("https://discord.com/api/webhooks/"))

    def test_find_new_jobs_dedupes_ids_urls_expired_and_min_fit(self) -> None:
        today = dt.date(2026, 12, 19)
        prev = [
            _sample_job("id-1", "Existing by ID", "https://example.edu/jobs/1"),
            _sample_job("id-old", "Existing by URL", "https://example.edu/jobs/2/"),
        ]
        curr = [
            _sample_job("id-1", "Existing by ID", "https://example.edu/jobs/1"),
            _sample_job("id-new-same-url", "Same URL new ID", "https://example.edu/jobs/2"),
            _sample_job("id-expired", "Expired Role", "https://example.edu/jobs/3", deadline="2026-12-01"),
            _sample_job("id-low", "Low Fit Role", "https://example.edu/jobs/4", fit_score=32),
            _sample_job("id-high", "High Fit Role", "https://example.edu/jobs/5", fit_score=82),
        ]

        all_new = notify_discord.find_new_jobs(curr, prev, min_fit=0, today=today)
        self.assertEqual([j["job_id"] for j in all_new], ["id-low", "id-high"])

        filtered = notify_discord.find_new_jobs(curr, prev, min_fit=51, today=today)
        self.assertEqual([j["job_id"] for j in filtered], ["id-high"])

    def test_payload_splits_high_fit_loud_and_low_fit_silent(self) -> None:
        high = _sample_job("h1", "FabLab Lead", "https://example.edu/fablab", fit_score=84, llm_confidence=90)
        low = _sample_job("l1", "W3 Professorship", "https://example.edu/prof", fit_score=28, llm_confidence=92)

        mixed_payload = notify_discord.build_discord_payload(
            [low, high],
            site_url="https://recycled-pathos.github.io/PositionSearch",
        )
        assert mixed_payload is not None
        self.assertNotIn("flags", mixed_payload)
        self.assertEqual(mixed_payload["allowed_mentions"], {"parse": []})
        self.assertEqual(len(mixed_payload["embeds"]), 2)
        self.assertEqual(mixed_payload["embeds"][0]["color"], notify_discord.COLOR_HIGH_FIT)
        self.assertIn("FabLab Lead", mixed_payload["embeds"][0]["description"])
        self.assertEqual(mixed_payload["embeds"][1]["color"], notify_discord.COLOR_OTHER)
        self.assertIn("W3 Professorship", mixed_payload["embeds"][1]["description"])

        quiet_payload = notify_discord.build_discord_payload(
            [low],
            site_url="https://recycled-pathos.github.io/PositionSearch",
        )
        assert quiet_payload is not None
        self.assertEqual(quiet_payload.get("flags"), notify_discord.DISCORD_SUPPRESS_NOTIFICATIONS_FLAG)
        self.assertEqual(len(quiet_payload["embeds"]), 1)

    def test_payload_sanitizes_mentions_and_respects_size_limit(self) -> None:
        tricky = [
            _sample_job(
                f"j{i}",
                f"@everyone [Click](https://evil.test) Lab Engineer #{i} " + ("x" * 120),
                f"https://example.edu/jobs/{i}",
                fit_score=80 if i < 12 else 35,
                fit_note="@here " + ("Requirement details " * 8),
            )
            for i in range(25)
        ]
        payload = notify_discord.build_discord_payload(
            tricky,
            site_url="https://recycled-pathos.github.io/PositionSearch",
        )
        assert payload is not None
        serialized = json.dumps(payload)
        self.assertNotIn("@everyone", serialized)
        self.assertNotIn("@here", serialized)
        self.assertNotIn("https://evil.test", serialized)
        total_embed_chars = sum(
            len(e.get("title", "")) + len(e.get("description", "")) for e in payload["embeds"]
        )
        self.assertLessEqual(total_embed_chars, 6000)

    def test_cli_guards_missing_secret_missing_prev_and_test_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            curr_path = Path(tmp) / "jobs.json"
            curr_path.write_text(
                json.dumps({"jobs": [_sample_job("j1", "Media Lab Tech", "https://example.edu/1")]}),
                encoding="utf-8",
            )

            # Missing secret skips cleanly
            with mock.patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": ""}, clear=False):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = notify_discord.main(["--current-jobs", str(curr_path)])
                self.assertEqual(rc, 0)
                self.assertIn("not configured", buf.getvalue())

            # Missing previous jobs skips cleanly (even in dry-run)
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = notify_discord.main(["--current-jobs", str(curr_path), "--dry-run"])
            self.assertEqual(rc, 0)
            self.assertIn("Previous live jobs.json unavailable", buf.getvalue())

            # --test --dry-run outputs valid preview payload
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = notify_discord.main(["--current-jobs", str(curr_path), "--test", "--dry-run"])
            self.assertEqual(rc, 0)
            parsed = json.loads(buf.getvalue())
            self.assertIn("[TEST]", parsed["content"])
            self.assertEqual(len(parsed["embeds"]), 1)


if __name__ == "__main__":
    unittest.main()

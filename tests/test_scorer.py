"""Tests for bilingual deterministic scoring, context guards, role/student detection, and deadline parsing."""

from __future__ import annotations

import unittest
from pathlib import Path

import yaml

from scraper.models import RawJob
from scraper.scorer import extract_deadline, extract_pay_grade, score_posting

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestScorer(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.taxonomy = yaml.safe_load((REPO_ROOT / "config" / "taxonomy.yaml").read_text(encoding="utf-8"))
        cls.art_uni = {
            "id": "khm-koeln",
            "name": "Kunsthochschule für Medien Köln",
            "short_name": "KHM Köln",
            "city": "Köln",
            "state": "Nordrhein-Westfalen",
            "tier": "public_art_uni",
            "context_required": False,
        }
        cls.fh_uni = {
            "id": "th-koeln-kisd",
            "name": "TH Köln – KISD & Cologne Game Lab",
            "short_name": "TH Köln / KISD",
            "city": "Köln",
            "state": "Nordrhein-Westfalen",
            "tier": "fh_design_media",
            "context_required": True,
        }

    def test_matches_all_five_categories(self) -> None:
        cases = [
            (
                "Künstlerisch-wissenschaftliche*r Mitarbeiter*in Medienkunst & Sound Art (m/w/d)",
                "Zeitbasierte Medien und Klangkunst, TV-L E13. Bewerbungsfrist: 15.03.2027.",
                "new_media_art",
                "academic_artistic_staff",
            ),
            (
                "Werkstattleitung Elektronikwerkstatt & Physical Computing (m/w/d)",
                "Betreuung von Mikrocontroller-, Sensorik- und Prototyping-Projekten im Medienlabor.",
                "electronics_workshops",
                "workshop_lab",
            ),
            (
                "Professur W2 für Künstliche Intelligenz in Kunst und Gestaltung",
                "Forschung zu Generative AI, Machine Learning und Critical AI. Frist: 28. Februar 2027.",
                "ai_in_art",
                "professorship",
            ),
            (
                "Lehrkraft für besondere Aufgaben (LfbA) Creative Coding & XR / Interaktionsgestaltung",
                "Teaching Creative Technologies, Realtime Graphics and Interactive Media.",
                "creative_tech",
                "lecturer",
            ),
            (
                "Guest Professor for Art and Technology / Media Environments",
                "Hybrid Media and Speculative Design studio teaching.",
                "tech_and_design",
                "professorship",
            ),
        ]
        for title, snippet, expected_cat, expected_role in cases:
            job = score_posting(
                RawJob("khm-koeln", title, "https://www.khm.de/jobs/1", snippet),
                self.art_uni,
                self.taxonomy,
            )
            self.assertEqual(job.status_tier, "matched", f"Expected matched for: {title}")
            self.assertIn(expected_cat, job.categories, f"Missing {expected_cat} for: {title}")
            self.assertEqual(job.role_type, expected_role, f"Wrong role for: {title}")
            self.assertFalse(job.is_student_role)

    def test_hard_exclusions_and_traditional_workshops(self) -> None:
        admin = score_posting(
            RawJob(
                "khm-koeln",
                "Sachbearbeitung Finanzbuchhaltung / Drittmittelbewirtschaftung (m/w/d)",
                "https://www.khm.de/jobs/admin",
                "Verwaltung von Forschungsprojekten im Bereich Medien.",
            ),
            self.art_uni,
            self.taxonomy,
        )
        self.assertTrue(admin.hard_excluded)
        self.assertEqual(admin.status_tier, "excluded")

        ceramics = score_posting(
            RawJob(
                "khm-koeln",
                "Werkstattleitung Keramikwerkstatt (m/w/d)",
                "https://www.khm.de/jobs/keramik",
                "Brennofen, Ton und klassische Bildhauerei.",
            ),
            self.art_uni,
            self.taxonomy,
        )
        self.assertTrue(ceramics.hard_excluded)
        self.assertEqual(ceramics.status_tier, "excluded")

    def test_context_required_multi_faculty_guard(self) -> None:
        # Accepted: Design/KISD interaction job at TH Köln
        kisd_job = score_posting(
            RawJob(
                "th-koeln-kisd",
                "Wissenschaftliche*r Mitarbeiter*in Physical Computing & Interaction Design (KISD)",
                "https://www.th-koeln.de/stellen/kisd-1",
                "Köln International School of Design – Prototyping und Interaktionsgestaltung.",
            ),
            self.fh_uni,
            self.taxonomy,
        )
        self.assertFalse(kisd_job.hard_excluded)
        self.assertEqual(kisd_job.status_tier, "matched")

        # Rejected: Pure mechanical/automotive engineering electronics job at TH Köln
        mech_job = score_posting(
            RawJob(
                "th-koeln-kisd",
                "Laboringenieur*in Elektronik und Sensorik (Fakultät für Fahrzeugtechnik / Maschinenbau)",
                "https://www.th-koeln.de/stellen/mech-1",
                "Prüfstand für Verbrennungsmotoren, Maschinenbau und Fahrzeugtechnik.",
            ),
            self.fh_uni,
            self.taxonomy,
        )
        self.assertTrue(mech_job.hard_excluded)
        self.assertEqual(mech_job.status_tier, "excluded")

        # Rejected: Wirtschaftsinformatik IT-Venture-Design professorship at FH (business IT, not art/design faculty)
        biz_job = score_posting(
            RawJob(
                "th-koeln-kisd",
                'Professur "Wirtschaftsinformatik und Datenbanken mit dem Schwerpunkt IT-Venture-Design" (m/w/d)',
                "https://jobs.hs-duesseldorf.de/Professur-Wirtschaftsinformatik-de-j482.html",
                "Fachbereich Wirtschaftswissenschaften, Wirtschaftsinformatik.",
            ),
            self.fh_uni,
            self.taxonomy,
        )
        self.assertTrue(biz_job.hard_excluded)
        self.assertEqual(biz_job.status_tier, "excluded")

        # Recall-first: Interesting sensing / deep-learning / computer-vision role at FH passes to Gemini!
        sensing_job = score_posting(
            RawJob(
                "hawk-hildesheim",
                "Wissenschaftliche*r Mitarbeiter*in (m/w/d) im Bereich fernerkundliches Monitoring urbaner Baumbestände",
                "https://bewerbung.hawk.de/jobposting/remote-sensing-1",
                "Deep Learning, Computer Vision, Fernerkundung und Sensorik.",
            ),
            self.fh_uni,
            self.taxonomy,
        )
        self.assertFalse(sensing_job.hard_excluded)
        self.assertEqual(sensing_job.status_tier, "matched")

    def test_student_role_detection(self) -> None:
        shk = score_posting(
            RawJob(
                "khm-koeln",
                "Studentische Hilfskraft (SHK) im Medienlabor / Creative Coding (m/w/d)",
                "https://www.khm.de/jobs/shk",
                "Unterstützung der Studierenden im Elektroniklabor.",
            ),
            self.art_uni,
            self.taxonomy,
        )
        self.assertTrue(shk.is_student_role)
        self.assertEqual(shk.role_type, "student_assistant")
        self.assertEqual(shk.status_tier, "matched")

    def test_deadline_and_pay_grade_extraction(self) -> None:
        self.assertEqual(extract_deadline("Bewerbungsfrist: 15.03.2027."), "2027-03-15")
        self.assertEqual(extract_deadline("Bewerbungsschluss bis zum 28. Februar 2027"), "2027-02-28")
        self.assertEqual(extract_deadline("Application deadline: April 10, 2027"), "2027-04-10")
        self.assertEqual(extract_pay_grade("Besoldungsgruppe W2"), "W2")
        self.assertEqual(extract_pay_grade("Vergütung nach TV-L E13 (50%)"), "TV-L E13")
        self.assertEqual(extract_pay_grade("Entgeltgruppe 11 TV-L"), "EG 11")
        self.assertIsNone(extract_pay_grade("m/w 20h pro Woche"))


if __name__ == "__main__":
    unittest.main()

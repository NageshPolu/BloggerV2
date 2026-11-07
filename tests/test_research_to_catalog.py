"""Fail-closed unit tests for new article-to-catalog handoff."""
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import research_to_catalog as intake

NOW = datetime(2026, 11, 6, 12, tzinfo=timezone.utc)
TITLE = "SAP Joule Architecture for Enterprise Administrators"
URLS = ["https://news.sap.com/2026/example", "https://help.sap.com/docs/example"]


def review(**changes):
    data = dict(quality=96, seo=94, geo=92, evidence="HIGH", supported=True,
                topical=True, fresh=True, duplicate=False)
    data.update(changes)
    return data


def article(date="2026-11-06", title=TITLE):
    return {"title": title, "event_date": date,
            "description": "A source-grounded guide to enterprise implementations.",
            "paragraphs": [
                {"heading": "Architecture evidence", "text": "A practical architectural implementation " * 24,
                 "source_urls": URLS} for _ in range(6)
            ]}


class IntakeGuardTests(unittest.TestCase):
    @patch.object(intake.ARTICLES.__class__, "exists", return_value=False)
    def test_valid_review_creates_matching_slug_and_source_hosts(self, exists):
        slug, meta, body = intake.prepare(article(), review(), NOW, {}, [])
        self.assertTrue(slug.endswith("20261106"))
        self.assertEqual(meta["review_status"], "approved_source_checked")
        self.assertEqual(set(meta["source_hosts"]), {"news.sap.com", "help.sap.com"})
        self.assertIn("<h1>" + TITLE + "</h1>", body)

    def test_unreviewed_candidate_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "gate"):
            intake.prepare(article(), review(quality=90), NOW, {}, [])

    def test_stale_candidate_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "recent-news"):
            intake.prepare(article(date="2026-10-20"), review(), NOW, {}, [])

    def test_catalog_topic_collision_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "Already covered"):
            intake.prepare(article(), review(), NOW, {"other": {"title": TITLE}}, [])

    def test_auto_candidate_slots_try_both_streams(self):
        noon_amsterdam = datetime(2026, 11, 6, 11, tzinfo=timezone.utc)
        self.assertEqual(intake.candidate_slots("auto", noon_amsterdam),
                         ["morning", "evening"])
        self.assertEqual(intake.candidate_slots("morning", noon_amsterdam),
                         ["morning"])

    def test_content_rejection_becomes_no_eligible_not_operational_failure(self):
        with patch.object(intake.publisher_guard, "generate_unique_article",
                          side_effect=RuntimeError("Editorial gate rejected after bounded revision: low")):
            with self.assertRaises(intake.NoEligibleCandidate):
                intake.select_candidate("morning", NOW, {}, [])

    def test_operational_review_failure_stays_red(self):
        with patch.object(intake.publisher_guard, "generate_unique_article",
                          side_effect=RuntimeError(
                              "Independent editorial review unavailable; publication blocked: HTTP 503")):
            with self.assertRaisesRegex(RuntimeError, "HTTP 503") as captured:
                intake.select_candidate("morning", NOW, {}, [])
        self.assertNotIsInstance(captured.exception, intake.NoEligibleCandidate)

    def test_deterministic_prepare_rejection_reselects_once_in_same_stream(self):
        one_source = article(title="First Candidate With One Source")
        for paragraph in one_source["paragraphs"]:
            paragraph["source_urls"] = [URLS[0]]
        second = article(title="Second Candidate With Two Sources")
        with patch.object(intake.publisher_guard, "generate_unique_article",
                          side_effect=[(one_source, review()), (second, review())]) as generated:
            slot, slug, meta, body, selected_article, selected_review, failures = \
                intake.select_candidate("morning", NOW, {}, [])
        self.assertEqual(slot, "morning")
        self.assertEqual(generated.call_count, 2)
        self.assertEqual(failures[0]["attempt"], 1)
        self.assertIn("two distinct verified primary URLs", failures[0]["reason"])
        self.assertEqual(selected_article["title"], "Second Candidate With Two Sources")
        self.assertEqual(meta["review_status"], "approved_source_checked")

    def test_auto_falls_back_to_second_stream_without_weakening_prepare(self):
        first_error = RuntimeError("Editorial gate rejected after bounded revision")
        valid = (article(), review())
        with patch.object(intake.publisher_guard, "generate_unique_article",
                          side_effect=[first_error, valid]) as generated:
            slot, slug, meta, body, selected_article, selected_review, failures = \
                intake.select_candidate("auto",
                                        datetime(2026, 11, 6, 11, tzinfo=timezone.utc),
                                        {}, [])
        self.assertEqual(slot, "evening")
        self.assertEqual(generated.call_count, 2)
        self.assertEqual(failures[0]["slot"], "morning")
        self.assertEqual(meta["review_status"], "approved_source_checked")
        self.assertIn("<h1>" + TITLE + "</h1>", body)


if __name__ == "__main__":
    unittest.main()

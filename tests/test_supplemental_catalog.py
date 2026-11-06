"""Fail-closed tests for supplemental exact-catalog article selection."""
import unittest
from datetime import datetime, timezone

import supplemental_catalog as queue

NOW = datetime(2026, 11, 6, 12, tzinfo=timezone.utc)


def approved(title="SAP Secure Architecture and Governance", date="2026-11-05", quality=9):
    return {"title": title, "source_date": date, "review_status": "approved_source_checked",
            "quality_score": quality, "label": "approved-example",
            "source_hosts": ["sap.com"]}


class SupplementalCatalogTests(unittest.TestCase):
    def setUp(self):
        self.old = queue.load_article
        queue.load_article = lambda slug: (None, None, None, None)

    def tearDown(self):
        queue.load_article = self.old

    def test_selects_recent_source_checked_article(self):
        assert queue.ranked_candidates({"example": approved()}, [], NOW)[0][1] == "example"

    def test_rejects_unapproved_low_quality_or_stale_articles(self):
        invalid = [
            dict(approved(), review_status="draft"),
            dict(approved(), quality_score=7),
            dict(approved(), source_date="2026-10-10"),
            dict(approved(), source_date="2026-11-07"),
            dict(approved(), source_date="invalid"),
        ]
        for item in invalid:
            with self.subTest(item=item):
                self.assertEqual(queue.ranked_candidates({"example": item}, [], NOW), [])

    def test_duplicate_title_is_rejected(self):
        history = [{"title": approved()["title"]}]
        self.assertEqual(queue.ranked_candidates({"example": approved()}, history, NOW), [])

    def test_recognizes_approved_posts_on_local_calendar_day(self):
        history = [
            {"published": "2026-11-06T08:10:00Z", "labels": ["approved-example"]},
            {"published": "2026-11-06T11:10:00Z", "labels": ["v2-2026-11-06-morning"]},
            {"published": "2026-11-05T23:30:00Z", "labels": ["approved-another"]},
        ]
        self.assertEqual(queue.todays_supplements(history, NOW), 2)


if __name__ == "__main__":
    unittest.main()

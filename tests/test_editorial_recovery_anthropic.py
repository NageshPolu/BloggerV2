"""Fail-closed 27-Nov editorial rescue keeps independent review and exact gates."""
import json
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

import agent
import editorial_recovery_anthropic_20261127 as rescue


class ReviewedRescueTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 27, 16, 10, tzinfo=timezone.utc)
        self.source = (
            'Migrating our Messages API to Rust. Traffic grew roughly 1,800 times. '
            'The Rust API passed about 98% of tests. CPU usage fell by about 8% to 10%. '
            'About 700 integration tests; 12 days of tests. About 70% less CPU per request; '
            'Claude wrote more than 80% of merged code. weakened assertions seven more places. ' * 30
        )
        self.approved = {'quality': 97, 'seo': 96, 'geo': 94, 'evidence': 'HIGH',
                         'supported': True, 'topical': True, 'fresh': True,
                         'duplicate': False, 'reasons': []}

    def run_rescue(self, history=(), published=date(2026, 11, 25), review=None, source=None):
        source = self.source if source is None else source
        with (patch.object(agent, 'source_page', return_value=('<html>official</html>', source)),
              patch.object(agent, 'publication_date', return_value=published),
              patch.object(agent, 'gemini', return_value=review or self.approved) as reviewer):
            return rescue.reviewed_recovery_candidate('evening', self.now, list(history)), reviewer

    def test_candidate_is_reviewed_and_within_length(self):
        (candidate, review), reviewer = self.run_rescue()
        self.assertEqual(review, self.approved)
        words = agent.validate_article_structure(candidate, {rescue.SOURCE_URL: self.source})[1]
        self.assertTrue(600 <= words <= 1100)
        self.assertEqual(reviewer.call_args.args[3], 'review')
        self.assertIn('OFFICIAL LIVE EVIDENCE:', reviewer.call_args.args[0])
        self.assertEqual(len(candidate['description']), len(candidate['description'].strip()))
        self.assertTrue(140 <= len(candidate['description']) <= 160)

    def test_reviewer_rejection_never_publishes(self):
        poor = dict(self.approved, supported=False, quality=80, reasons=['Unverified'])
        with self.assertRaisesRegex(RuntimeError, 'Independent editorial review rejected'):
            self.run_rescue(review=poor)

    def test_missing_source_or_stale_date_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, 'body not found'):
            self.run_rescue(source='unrelated text')
        with self.assertRaisesRegex(RuntimeError, 'published date'):
            self.run_rescue(published=date(2026, 11, 18))

    def test_missing_figure_in_source_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, 'missing research result'):
            self.run_rescue(source='Migrating our Messages API to Rust. only 98% here.')

    def test_duplicate_headline_fails_before_review(self):
        title = json.loads(rescue.CANDIDATE_PATH.read_text())['title']
        with self.assertRaisesRegex(RuntimeError, 'Duplicate'):
            self.run_rescue(history=[{'title': title}])


if __name__ == '__main__':
    unittest.main()


class EvidencePayloadSizeTests(unittest.TestCase):
    def test_evidence_payload_fits_when_every_figure_is_far_apart(self):
        figures = ['1,800', '98%', '8% to 10%', '700', '12 days', '70%', '80%',
                   'weakened assertions', 'seven more places']
        filler = 'Background paragraph text about the migration. ' * 120
        source = 'Migrating our Messages API to Rust. ' + ''.join(
            filler + 'Figure ' + f + ' reported here. ' for f in figures) + filler
        now = datetime(2026, 11, 27, 16, 10, tzinfo=timezone.utc)
        approved = {'quality': 97, 'seo': 96, 'geo': 94, 'evidence': 'HIGH',
                    'supported': True, 'topical': True, 'fresh': True,
                    'duplicate': False, 'reasons': []}
        with (patch.object(agent, 'source_page', return_value=('<html>official</html>', source)),
              patch.object(agent, 'publication_date', return_value=date(2026, 11, 25)),
              patch.object(agent, 'gemini', return_value=approved)):
            candidate, review = rescue.reviewed_recovery_candidate('evening', now, [])
        self.assertEqual(review, approved)

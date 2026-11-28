"""Fail-closed editorial rescue preserves independent review and exact Blogger gates."""
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

import agent
import editorial_recovery_protein_20261126 as rescue


class ReviewedRescueTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 26, 19, 10, tzinfo=timezone.utc)
        self.source = (
            'GPT-6 models demonstrate intrinsic protein-design capabilities. '
            'Official report of 24 November 2026: the study tested 322 minibinders and 35 '
            'showed binding. Specialist SolubleMPNN helped with sequences. '
            'There were 75 of 88 MDM2 designs with binding; 128 out of 182 antibody designs '
            'retained binding. In a computational benchmark 43.7 percent passed. '
            'Complete protein folding prediction had average TM-score 0.38 compared '
            'with 0.93 for ESMFold2. The research does not yet establish '
            'end-to-end zero-shot design without specialist models. ' * 40
        )
        self.approved = {
            'quality': 97, 'seo': 96, 'geo': 94,
            'evidence': 'HIGH', 'supported': True, 'topical': True,
            'fresh': True, 'duplicate': False, 'reasons': [],
        }

    def test_protein_candidate_requires_independent_source_grounded_review(self):
        with (patch.object(agent, 'source_page', return_value=('<html>official</html>', self.source)),
              patch.object(agent, 'publication_date', return_value=date(2026, 11, 24)),
              patch.object(agent, 'gemini', return_value=self.approved) as reviewer):
            candidate, review = rescue.reviewed_recovery_candidate('evening', self.now, [])
        self.assertEqual(review, self.approved)
        self.assertTrue(600 <= agent.validate_article_structure(
            candidate, {rescue.SOURCE_URL:self.source})[1] <= 1100)
        self.assertEqual(reviewer.call_args.args[3], 'review')
        self.assertIn('OFFICIAL LIVE EVIDENCE:', reviewer.call_args.args[0])
        self.assertIn('322', reviewer.call_args.args[0])

    def test_official_evidence_after_20k_is_still_checked_before_review(self):
        # Public publisher page can exceed source_page's research preview cap.
        # A true 0.93 result near the end must be independently verified, not
        # invented or silently skipped due truncated source data.
        html = ('<html><body>GPT-6 protein-design capabilities. ' +
                ('Background navigation text. ' * 1300) +
                self.source + '</body></html>')
        original_preview = ' '.join(html.replace('<html><body>', '')
                                    .replace('</body></html>', '').split())[:20000]
        self.assertNotIn('0.93', original_preview)
        with (patch.object(agent,'source_page',return_value=(html, original_preview)),
              patch.object(agent,'publication_date',return_value=date(2026,11,24)),
              patch.object(agent,'gemini',return_value=self.approved) as reviewer):
            article, review = rescue.reviewed_recovery_candidate('evening', self.now, [])
        self.assertIn('0.93', reviewer.call_args.args[0])
        self.assertTrue(agent.review_passes(review))

    def test_reviewer_rejection_never_publishes_or_approves(self):
        poor = dict(self.approved, supported=False, quality=89,
                    reasons=['Unverified claim'])
        with (patch.object(agent,'source_page',return_value=('<html>official</html>',self.source)),
              patch.object(agent,'publication_date',return_value=date(2026,11,24)),
              patch.object(agent,'gemini',return_value=poor)):
            with self.assertRaisesRegex(RuntimeError, 'Independent editorial review rejected'):
                rescue.reviewed_recovery_candidate('evening', self.now, [])

    def test_candidate_fails_if_official_source_or_freshness_is_missing(self):
        with patch.object(agent, 'source_page', return_value=('<html>no evidence</html>',
                                                                'some unrelated text')):
            with patch.object(agent,'publication_date',return_value=date(2026,11,24)):
                with self.assertRaisesRegex(RuntimeError, 'body not found'):
                    rescue.reviewed_recovery_candidate('evening', self.now, [])
        with (patch.object(agent,'source_page',return_value=('<html>official</html>',self.source)),
              patch.object(agent,'publication_date',return_value=date(2026,11,18))):
            with self.assertRaisesRegex(RuntimeError, 'published date'):
                rescue.reviewed_recovery_candidate('evening', self.now, [])

    def test_repeated_protein_headline_fails_before_review(self):
        from json import loads
        candidate = loads(rescue.CANDIDATE_PATH.read_text())
        history = [{'title':candidate['title']}]
        with (patch.object(agent,'source_page',return_value=('<html>official</html>',self.source)),
              patch.object(agent,'publication_date',return_value=date(2026,11,24)),
              patch.object(agent,'gemini') as reviewer):
            with self.assertRaisesRegex(RuntimeError, 'Duplicate Blogger headline'):
                rescue.reviewed_recovery_candidate('evening', self.now, history)
            reviewer.assert_not_called()

    def test_protein_workflow_trigger_is_exact_authorized_phrase(self):
        from pathlib import Path
        workflow=(Path(__file__).resolve().parents[1] / '.github/workflows/agent.yml').read_text()
        self.assertIn('Publish independently reviewed OpenAI protein research 2026-11-26', workflow)
        self.assertIn('python editorial_recovery_protein_20261126.py',workflow)


if __name__ == '__main__':
    unittest.main()

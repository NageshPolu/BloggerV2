"""Fail-closed editorial rescue preserves independent review and exact Blogger gates."""
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

import agent
import editorial_recovery_deepmind_20261125 as rescue


class ReviewedRescueTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 25, 19, 10, tzinfo=timezone.utc)
        self.source = (
            'Finding faster quantum algorithms with agents and formal verification. '
            'Gemini 4 agent teams verified proposals in Lean. '
            'Fusion 11.8x cost metric; qubits 5,650 to 4,338; '
            'Grover 2.57x; arcsin 290x. '
            'Cytochrome P450 2.5x. A photochemical 8x. '
            + ('All results are mathematical resource estimates, not hardware deployment. ' * 70)
        )
        self.approved = {
            'quality': 97, 'seo': 96, 'geo': 94,
            'evidence': 'HIGH', 'supported': True, 'topical': True,
            'fresh': True, 'duplicate': False, 'reasons': [],
        }

    def test_candidate_remains_subject_to_separate_source_grounded_review(self):
        with (patch.object(agent, 'source_page', return_value=('<html>official</html>', self.source)),
              patch.object(agent, 'publication_date', return_value=date(2026, 11, 23)),
              patch.object(agent, 'gemini', return_value=self.approved) as reviewer):
            candidate, review = rescue.reviewed_recovery_candidate('evening', self.now, [])
        self.assertEqual(review, self.approved)
        self.assertTrue(600 <= agent.validate_article_structure(
            candidate, {rescue.SOURCE_URL:self.source})[1] <= 1100)
        self.assertEqual(reviewer.call_args.args[3], 'review')
        self.assertIn('OFFICIAL LIVE EVIDENCE:', reviewer.call_args.args[0])
        self.assertIn('11.8', reviewer.call_args.args[0])

    def test_reviewer_rejection_never_publishes_or_approves(self):
        poor = dict(self.approved, supported=False, quality=89,
                    reasons=['Unverified claim'])
        with (patch.object(agent,'source_page',return_value=('<html>official</html>',self.source)),
              patch.object(agent,'publication_date',return_value=date(2026,11,23)),
              patch.object(agent,'gemini',return_value=poor)):
            with self.assertRaisesRegex(RuntimeError, 'Independent editorial review rejected'):
                rescue.reviewed_recovery_candidate('evening', self.now, [])

    def test_candidate_fails_if_official_source_or_freshness_is_missing(self):
        with patch.object(agent, 'source_page', return_value=('<html>no evidence</html>',
                                                                'some unrelated text')):
            with patch.object(agent,'publication_date',return_value=date(2026,11,23)):
                with self.assertRaisesRegex(RuntimeError, 'body not found'):
                    rescue.reviewed_recovery_candidate('evening', self.now, [])
        with (patch.object(agent,'source_page',return_value=('<html>official</html>',self.source)),
              patch.object(agent,'publication_date',return_value=date(2026,11,18))):
            with self.assertRaisesRegex(RuntimeError, 'published date'):
                rescue.reviewed_recovery_candidate('evening', self.now, [])

    def test_repeated_headline_fails_before_review(self):
        from json import loads
        candidate = loads(rescue.CANDIDATE_PATH.read_text())
        history = [{'title':candidate['title']}]
        with (patch.object(agent,'source_page',return_value=('<html>official</html>',self.source)),
              patch.object(agent,'publication_date',return_value=date(2026,11,23)),
              patch.object(agent,'gemini') as reviewer):
            with self.assertRaisesRegex(RuntimeError, 'Duplicate Blogger headline'):
                rescue.reviewed_recovery_candidate('evening', self.now, history)
            reviewer.assert_not_called()

    def test_workflow_trigger_is_exact_authorized_phrase(self):
        from pathlib import Path
        workflow=(Path(__file__).resolve().parents[1] / '.github/workflows/agent.yml').read_text()
        self.assertIn('Publish independently reviewed DeepMind quantum research 2026-11-25', workflow)
        self.assertIn('python editorial_recovery_deepmind_20261125.py',workflow)


if __name__ == '__main__':
    unittest.main()

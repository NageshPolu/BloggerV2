"""Regression test: reviewed intake must receive the already-configured fallback key."""
import unittest
from pathlib import Path


class ReviewedIntakeWorkflowConfigTests(unittest.TestCase):
    def test_existing_drafting_and_independent_review_keys_are_forwarded(self):
        workflow=Path('.github/workflows/reviewed-catalog-intake.yml').read_text()
        self.assertIn('GROQ_API_KEY: ${{ secrets.GROQ_API_KEY }}',workflow)
        self.assertIn('GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}',workflow)
        self.assertIn('python -m unittest discover -s tests -v',workflow)
        self.assertIn('python research_to_catalog.py --slot "$slot"',workflow)
        self.assertIn('gh pr create --base main',workflow)
        self.assertNotIn('publish_approved_catalog.py',workflow)
        self.assertNotIn('publisher_guard.py --mode run',workflow)


if __name__ == '__main__':
    unittest.main()

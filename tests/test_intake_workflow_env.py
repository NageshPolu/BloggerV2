"""Regression test: reviewed intake must receive the already-configured fallback key."""
import unittest
from pathlib import Path


class ReviewedIntakeWorkflowConfigTests(unittest.TestCase):
    def test_existing_drafting_and_independent_review_keys_are_forwarded(self):
        workflow=Path('.github/workflows/reviewed-catalog-intake.yml').read_text()
        self.assertIn('GROQ_API_KEY: ${{ secrets.GROQ_API_KEY }}',workflow)
        self.assertIn('GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}',workflow)
        self.assertIn("GROQ_MAX_OUTPUT_TOKENS: '3000'",workflow)
        self.assertIn("ARTICLE_SOURCE_CHARS: '3500'",workflow)
        self.assertIn("ARTICLE_MAX_SOURCES: '3'",workflow)
        self.assertIn("ARTICLE_HISTORY_TITLES: '35'",workflow)
        # Default scheduled publisher keeps its original, unmodified budgets.
        publisher=Path('.github/workflows/agent.yml').read_text()
        self.assertNotIn('ARTICLE_MAX_SOURCES',publisher)
        agent=Path('agent.py').read_text()
        self.assertIn("ARTICLE_SOURCE_CHARS', '9000'",agent)
        self.assertIn('python -m unittest discover -s tests -v',workflow)
        self.assertIn('python research_to_catalog.py --slot "$slot"',workflow)
        self.assertIn('reviewed-intake-recovery', workflow)
        self.assertIn('.reviewed-intake-trigger', workflow)
        self.assertIn('git switch -c "$branch" origin/main', workflow)
        self.assertIn('gh pr create --base main',workflow)
        self.assertIn('GitHub Actions is not permitted to create or approve pull requests', workflow)
        self.assertIn('CONNECTOR_HANDOFF_REQUIRED branch=$branch', workflow)
        self.assertIn('echo "$pr_output" >&2', workflow)
        self.assertNotIn('gh pr create --base main --head "$branch" || true', workflow)
        self.assertNotIn('publish_approved_catalog.py',workflow)
        self.assertNotIn('publisher_guard.py --mode run',workflow)


if __name__ == '__main__':
    unittest.main()

"""Ensure production environment overrides cannot create oversized source prompts."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import agent


class BoundedPromptTests(unittest.TestCase):
    def test_revisions_use_only_allowed_urls_but_reviewer_sees_full_evidence(self):
        urls = ["https://news.sap.com/verified-a",
                "https://news.sap.com/verified-b"]
        sources = {u: "FULL_EVIDENCE_CONTENT_" + ("trusted feature detail " * 80)
                   for u in urls}
        article = {"title": "Distinct SAP practitioner controls",
                   "description": "A specific review of release controls",
                   "event_date": "2026-11-24",
                   "paragraphs": [
                       {"heading": "Check " + str(i),
                        "text": "Evidence-linked practical control " * 40,
                        "source_urls": [urls[i % 2]]}
                       for i in range(6)]}
        good = dict(quality=97, seo=95, geo=94, evidence="HIGH",
                    supported=True, topical=True, fresh=True,
                    duplicate=False, reasons=[])
        bad = dict(good, quality=90, reasons=["Needs practical depth"])
        prompts = {"review": [], "repair": [], "draft": []}
        def generate(prompt, slot, schema, purpose="draft", search=False):
            prompts[purpose].append(prompt)
            if purpose == "review":
                return bad if len(prompts["review"]) == 1 else good
            return article
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(agent, "REPORT", Path(directory)), \\
                 mock.patch.object(agent, "public_research", return_value=(sources, 2)), \\
                 mock.patch.object(agent, "gemini", side_effect=generate):
                result, review = agent.make_article(
                    "morning", datetime(2026, 11, 24, tzinfo=timezone.utc), [])
        self.assertIs(result, article)
        self.assertTrue(agent.review_passes(review))
        self.assertEqual(len(prompts["repair"]), 1)
        self.assertIn("FULL_EVIDENCE_CONTENT_", prompts["review"][-1])
        self.assertNotIn("FULL_EVIDENCE_CONTENT_", prompts["repair"][0])
        self.assertIn("AUTHORIZED CITATION URLS", prompts["repair"][0])
        for url in urls:
            self.assertIn(url, prompts["repair"][0])
        self.assertIn("PRIMARY EVIDENCE:", prompts["review"][-1])

    def test_source_and_history_evidence_bounded_without_skipping_review(self):
        urls = [
            "https://news.sap.com/example/" + str(i)
            for i in range(3)
        ]
        sources = {u: "Verified source detail. " * 650 for u in urls}
        history = [
            {"title": "Previously published subject " + str(i), "published": "2026-11-20",
             "url": "https://www.nageshpolu.com/" + str(i)} for i in range(40)
        ]
        article = {
            "title": "Independent implementation analysis",
            "description": "Clearly stated implementation analysis",
            "event_date": "2026-11-24",
            "paragraphs": [
                {"heading": "Practical check " + str(i),
                 "text": ("Supported implementation finding " * 40),
                 "source_urls": [urls[i % 2]]} for i in range(6)
            ],
        }
        review = dict(quality=96, seo=95, geo=94, evidence="HIGH",
                      supported=True, topical=True, fresh=True,
                      duplicate=False, reasons=[])
        prompts = {}

        def mock_model(prompt, slot, schema, purpose="draft", search=False):
            prompts[purpose] = prompt
            return review if purpose == "review" else article

        with tempfile.TemporaryDirectory() as workdir:
            with mock.patch.object(agent, "REPORT", Path(workdir)):
                with mock.patch.object(agent, "public_research", return_value=(sources, 2)):
                    with mock.patch.object(agent, "gemini", side_effect=mock_model):
                        with mock.patch.dict("os.environ", {
                                "ARTICLE_SOURCE_CHARS": "3500",
                                "ARTICLE_MAX_SOURCES": "4",
                                "ARTICLE_HISTORY_TITLES": "35"}):
                            got_article, got_review = agent.make_article(
                                "morning", datetime(2026, 11, 24, tzinfo=timezone.utc), history)
        evidence = json.loads(prompts["draft"].split("PRIMARY EVIDENCE: ", 1)[1])
        self.assertEqual(len(evidence), 3)
        self.assertTrue(all(len(t) <= 1200 for t in evidence.values()))
        self.assertNotIn("Previously published subject 39", prompts["draft"])
        self.assertNotIn("Previously published subject 39", prompts["review"])
        self.assertIs(got_article, article)
        self.assertTrue(agent.review_passes(got_review))


if __name__ == "__main__":
    unittest.main()

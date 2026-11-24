"""Regression checks for the free-tier Groq drafting failover."""
import json
import os
import unittest
from unittest import mock

import agent


class GroqFallbackTests(unittest.TestCase):
    def test_draft_413_fails_closed_without_calling_forbidden_qwen(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "test-only"}, clear=False):
            with mock.patch.object(agent, "http", side_effect=RuntimeError("api.groq.com HTTP 413")) as http_mock:
                with mock.patch.object(agent, "_record_gemini_attempt") as record:
                    with self.assertRaisesRegex(RuntimeError, "Groq unavailable for draft"):
                        agent._groq_generate("Return JSON", {"type": "object"}, "draft")
        self.assertEqual(http_mock.call_count, 1)
        self.assertEqual(http_mock.call_args.args[2]["model"], "openai/gpt-oss-20b")
        self.assertTrue(any(c.args[0].get("status") == "REQUEST_SIZE" for c in record.call_args_list))

    def test_review_never_falls_back_to_drafting_model(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "test-only"}, clear=False):
            with mock.patch.object(agent, "http", side_effect=RuntimeError("api.groq.com HTTP 400")) as http_mock:
                with mock.patch.object(agent, "_record_gemini_attempt"):
                    with self.assertRaisesRegex(RuntimeError, "Groq unavailable for review"):
                        agent._groq_generate("Review", {"type": "object"}, "review")
        self.assertEqual(http_mock.call_count, 1)
        self.assertEqual(http_mock.call_args.args[2]["model"],
                         "openai/gpt-oss-120b")


if __name__ == "__main__":
    unittest.main()

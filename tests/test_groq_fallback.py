"""Regression checks for the free-tier Groq drafting failover."""
import json
import os
import unittest
from unittest import mock

import agent


class GroqFallbackTests(unittest.TestCase):
    def test_draft_uses_supported_qwen_fallback_on_groq_400(self):
        ok = json.dumps({
            "choices": [{"finish_reason": "stop",
                         "message": {"content": '{"title":"Source-checked draft"}'}}]
        }).encode()
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "test-only"}, clear=False):
            with mock.patch.object(agent, "http", side_effect=[
                RuntimeError("api.groq.com HTTP 400 (invalid_request_unclassified)"), ok
            ]) as http_mock:
                with mock.patch.object(agent, "_record_gemini_attempt"):
                    result = agent._groq_generate("Return JSON", {"type": "object"}, "draft")
        self.assertEqual(result["title"], "Source-checked draft")
        requests = [json.loads(c.args[2]) for c in http_mock.call_args_list]
        self.assertEqual([r["model"] for r in requests],
                         ["openai/gpt-oss-20b", "qwen/qwen3.8-27b"])
        self.assertEqual(requests[1]["reasoning_format"], "hidden")
        self.assertNotIn("include_reasoning", requests[1])

    def test_review_never_falls_back_to_drafting_model(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "test-only"}, clear=False):
            with mock.patch.object(agent, "http", side_effect=RuntimeError("api.groq.com HTTP 400")) as http_mock:
                with mock.patch.object(agent, "_record_gemini_attempt"):
                    with self.assertRaisesRegex(RuntimeError, "Groq unavailable for review"):
                        agent._groq_generate("Review", {"type": "object"}, "review")
        self.assertEqual(http_mock.call_count, 1)
        self.assertEqual(json.loads(http_mock.call_args.args[2])["model"],
                         "openai/gpt-oss-120b")


if __name__ == "__main__":
    unittest.main()

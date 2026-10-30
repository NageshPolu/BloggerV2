import copy
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone
import agent


class Rules(unittest.TestCase):
    def test_summer_and_winter_keep_amsterdam_seven(self):
        for date, hour in [('2026-09-07', 5), ('2026-12-07', 6)]:
            target = agent.target_time(date, 'morning')
            self.assertEqual(target.astimezone(timezone.utc).hour, hour)

    def test_dst_safe_due_slots_and_late_catchup(self):
        # Summer (CEST): morning becomes due at 06:45 local and stays due all day.
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-09-07T04:44:00+00:00')), [])
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-09-07T04:50:00+00:00')), ['morning'])
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-09-07T09:35:00+00:00')), ['morning'])
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-09-07T14:50:00+00:00')), ['morning', 'evening'])
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-09-07T20:00:00+00:00')), ['morning', 'evening'])

        # Winter (CET): the local-time behavior is identical across DST.
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-12-07T05:44:00+00:00')), [])
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-12-07T05:50:00+00:00')), ['morning'])
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-12-07T15:50:00+00:00')), ['morning', 'evening'])

    def test_sources_reject_lookalike_domain_and_non_https(self):
        self.assertTrue(agent.allowed_url('https://help.sap.com/docs/test', 'morning'))
        self.assertFalse(agent.allowed_url('https://help.sap.com.evil.test/doc', 'morning'))
        self.assertFalse(agent.allowed_url('http://help.sap.com/doc', 'morning'))
        self.assertFalse(agent.allowed_url('https://openai.com/news', 'morning'))

    def test_quality_never_accepts_low_or_missing_scores(self):
        good = dict(quality=95, seo=90, geo=90, evidence='HIGH',
                    supported=True, duplicate=False, topical=True, fresh=True)
        self.assertTrue(agent.review_passes(good))
        for field in ('quality', 'seo', 'geo'):
            bad = copy.deepcopy(good)
            bad[field] -= 1
            self.assertFalse(agent.review_passes(bad))
        self.assertFalse(agent.review_passes({}))
        self.assertFalse(agent.review_passes(dict(good, supported=False)))
        self.assertFalse(agent.review_passes(dict(good, duplicate=True)))
        self.assertFalse(agent.review_passes(dict(good, fresh=False)))

    def test_reconciliation_does_not_choose_between_duplicate_slot_posts(self):
        with self.assertRaises(RuntimeError):
            agent.single_post([{'id':'1'}, {'id':'2'}])
        self.assertIsNone(agent.single_post([]))
        self.assertEqual(agent.single_post([{'id':'1'}])['id'], '1')

    def test_live_verification_requires_exact_id_status_and_url(self):
        p = {'id':'42', 'status':'LIVE', 'url':'https://www.nageshpolu.com/a.html'}
        self.assertTrue(agent.verified_post(p, '42'))
        self.assertFalse(agent.verified_post(p, '43'))
        self.assertFalse(agent.verified_post(dict(p, status='SCHEDULED'), '42'))
        self.assertFalse(agent.verified_post(dict(p, url='https://evil.test/a'), '42'))

    def test_publication_date_prefers_primary_meta_over_related_times(self):
        raw = """<html><head><meta property="article:published_time" content="2025-06-08T10:00:00Z"></head>
        <body><time datetime="2026-09-17T09:00:00Z">Related story</time></body></html>"""
        self.assertEqual(str(agent.publication_date(raw)), '2025-06-08')

    def test_publication_date_reads_jsonld(self):
        raw = """<script type="application/ld+json">{"@type":"NewsArticle","datePublished":"2026-09-17T12:00:00Z"}</script>"""
        self.assertEqual(str(agent.publication_date(raw)), '2026-09-17')

    def test_interaction_text_reads_completed_model_output(self):
        response = {'status':'completed','steps':[
            {'type':'user_input','content':[{'type':'text','text':'ignored'}]},
            {'type':'model_output','content':[{'type':'text','text':'{"ok":true}'}]}
        ]}
        self.assertEqual(agent._interaction_text(response), '{"ok":true}')

    def test_interaction_text_rejects_failed_or_empty_response(self):
        with self.assertRaises(RuntimeError):
            agent._interaction_text({'status':'failed','steps':[]})
        with self.assertRaises(RuntimeError):
            agent._interaction_text({'status':'completed','steps':[]})

    def test_validate_article_structure_counts_words_and_sources(self):
        article = {'title':'T','description':'D','paragraphs':[
            {'heading':'H','text':'one two three four','source_urls':['https://blogs.nvidia.com/a']}
        ]}
        used, words = agent.validate_article_structure(
            article, {'https://blogs.nvidia.com/a':'evidence'})
        self.assertEqual(words, 4)
        self.assertEqual(used, {'https://blogs.nvidia.com/a'})

    def test_ai_source_window_prefers_48h_then_uses_bounded_fallback(self):
        self.assertEqual(agent.ai_source_window(0, False), 'fresh')
        self.assertEqual(agent.ai_source_window(2, False), 'fresh')
        self.assertEqual(agent.ai_source_window(3, False), 'fallback')
        self.assertEqual(agent.ai_source_window(7, False), 'fallback')
        self.assertEqual(agent.ai_source_window(3, True), 'reject')
        self.assertEqual(agent.ai_source_window(8, False), 'reject')
        self.assertEqual(agent.ai_source_window(-1, False), 'reject')

    def test_render_escapes_model_html(self):
        article = {'title':'Title', 'description':'Description', 'paragraphs':[
            {'heading':'<script>', 'text':'<img onerror=x>', 'source_urls':['https://help.sap.com/a']}]}
        rendered = agent.render(article)
        self.assertNotIn('<script>', rendered)
        self.assertNotIn('<img ', rendered)
        self.assertIn('&lt;script&gt;', rendered)



    def test_editorial_quota_fails_closed_before_publication(self):
        url = 'https://blogs.nvidia.com/blog/verified-update'
        article = {
            'title': 'Verified Update', 'description': 'Evidence-based analysis',
            'event_date': '2026-10-30',
            'paragraphs': [{'heading': 'Practical impact',
                            'text': 'verified ' * 650, 'source_urls': [url]}],
        }

        def fake_gemini(*args, **kwargs):
            if args[3] == 'review':
                raise RuntimeError('Gemini unavailable for review: generativelanguage.googleapis.com HTTP 429')
            return article

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(agent, 'REPORT', Path(directory)), \
                 patch.object(agent, 'public_research', return_value=({url: 'Primary evidence'}, 2)), \
                 patch.object(agent, 'gemini', side_effect=fake_gemini):
                with self.assertRaisesRegex(RuntimeError, 'Independent editorial review unavailable'):
                    agent.make_article('evening', datetime.fromisoformat('2026-10-30T18:00:00+00:00'), [])

if __name__ == '__main__':
    unittest.main()

import copy
import unittest
from datetime import datetime, timezone
import agent


class Rules(unittest.TestCase):
    def test_summer_and_winter_keep_amsterdam_seven(self):
        for date, hour in [('2026-09-07', 5), ('2026-12-07', 6)]:
            target = agent.target_time(date, 'morning')
            self.assertEqual(target.astimezone(timezone.utc).hour, hour)

    def test_dst_safe_preparation_and_recovery_windows(self):
        # Summer (CEST): 04:50 UTC = 06:50 Amsterdam; 05:50 UTC is the stale paired trigger.
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-09-07T04:50:00+00:00')), ['morning'])
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-09-07T05:20:00+00:00')), ['morning'])
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-09-07T05:50:00+00:00')), [])
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-09-07T14:50:00+00:00')), ['evening'])
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-09-07T15:20:00+00:00')), ['evening'])
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-09-07T15:50:00+00:00')), [])

        # Winter (CET): 05:50 UTC = 06:50 Amsterdam; 04:50 UTC is the stale paired trigger.
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-12-07T04:50:00+00:00')), [])
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-12-07T05:50:00+00:00')), ['morning'])
        self.assertEqual(agent.due_slots(datetime.fromisoformat('2026-12-07T06:20:00+00:00')), ['morning'])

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

    def test_render_escapes_model_html(self):
        article = {'title':'Title', 'description':'Description', 'paragraphs':[
            {'heading':'<script>', 'text':'<img onerror=x>', 'source_urls':['https://help.sap.com/a']}]}
        rendered = agent.render(article)
        self.assertNotIn('<script>', rendered)
        self.assertNotIn('<img ', rendered)
        self.assertIn('&lt;script&gt;', rendered)


if __name__ == '__main__':
    unittest.main()

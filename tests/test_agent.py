import copy
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone
import agent


class Rules(unittest.TestCase):
    def test_previous_evening_catchup_is_yesterday_only_and_within_24h(self):
        now = datetime.fromisoformat('2026-11-25T07:55:00+00:00')
        agent.validate_catchup_date('run', 'evening', '2026-11-24', now)
        for mode, slot, date, when in [
            ('preflight', 'evening', '2026-11-24', now),
            ('run', 'morning', '2026-11-24', now),
            ('run', 'evening', '2026-11-23', now),
            ('run', 'evening', '2026-11-24',
             datetime.fromisoformat('2026-11-25T17:01:00+00:00')),
        ]:
            with self.assertRaisesRegex(RuntimeError, 'Catch-up permitted only'):
                agent.validate_catchup_date(mode, slot, date, when)

    def test_recovered_evening_uses_prior_label_without_changing_live_publish_time(self):
        from unittest.mock import MagicMock
        now = datetime.fromisoformat('2026-11-25T07:55:00+00:00')
        post = {'id': '88', 'status': 'LIVE',
                'title': 'Verified AI article',
                'url': 'https://www.nageshpolu.com/2026/11/verified-ai.html'}
        blog = MagicMock()
        blog.posts.return_value = [post]
        blog.call.return_value = post
        with patch.object(agent, 'http', return_value=b'<html>Verified AI article</html>'):
            got = agent.run_slot(blog, 'evening', now, intended_date='2026-11-24')
        self.assertEqual(got['status'], 'PASS')
        blog.posts.assert_called_once_with('v2-2026-11-24-evening')
        self.assertFalse(any(call.args[0].endswith('/publish') for call in blog.call.call_args_list))

    def test_live_post_with_public_429_is_degraded_not_pass_or_failure(self):
        from unittest.mock import MagicMock
        now = datetime.fromisoformat('2026-11-27T10:53:00+00:00')
        post = {'id': '77', 'status': 'LIVE', 'title': 'Live article',
                'url': 'https://www.nageshpolu.com/2026/11/live-article.html'}
        blog = MagicMock()
        blog.posts.return_value = [post]
        blog.call.return_value = post
        with patch.object(agent, 'http', side_effect=RuntimeError('www.nageshpolu.com HTTP 429')), \
             patch.object(agent.time, 'sleep'):
            got = agent.run_slot(blog, 'morning', now)
        self.assertEqual(got['status'], 'DEGRADED')
        self.assertTrue(got['verified_by_blogger_api'])
        self.assertFalse(got['public_html_verified'])
        self.assertFalse(any(c.args[0].endswith('/publish') or c.args[1:2] == ('POST',)
                             for c in blog.call.call_args_list))

    def test_non_429_public_error_still_fails_closed(self):
        from unittest.mock import MagicMock
        now = datetime.fromisoformat('2026-11-27T10:53:00+00:00')
        post = {'id': '77', 'status': 'LIVE', 'title': 'Live article',
                'url': 'https://www.nageshpolu.com/2026/11/live-article.html'}
        blog = MagicMock()
        blog.posts.return_value = [post]
        blog.call.return_value = post
        with patch.object(agent, 'http', side_effect=RuntimeError('www.nageshpolu.com HTTP 404')):
            with self.assertRaisesRegex(RuntimeError, 'Public URL verification failed'):
                agent.run_slot(blog, 'morning', now)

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
        # Blogger renders description as the first visible paragraph.
        self.assertEqual(words, 5)
        self.assertEqual(used, {'https://blogs.nvidia.com/a'})

    def test_rendered_description_fills_five_word_body_shortfall_without_padding(self):
        url = 'https://blogs.nvidia.com/verified'
        article = {'title':'Verified AI News',
                   'description':'Official research confirms a new enterprise deployment milestone',
                   'paragraphs':[{'heading':'Analysis', 'text':' '.join(['grounded'] * 595),
                                  'source_urls':[url]}]}
        used, words = agent.validate_article_structure(article, {url:'Official evidence'})
        self.assertEqual(words, 603)
        self.assertEqual(used, {url})
        html = agent.render(article)
        self.assertIn(article['description'], html)
        # The published text remains untouched; its independent source/quality
        # review continues on exactly the article rendered to Blogger.
        self.assertEqual(len(article['paragraphs'][0]['text'].split()), 595)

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



    def test_editor_review_history_is_bounded_and_excludes_post_bodies(self):
        import json
        history = [
            {'title': 'Topic ' + str(i),
             'published': '2026-11-05T08:00:00Z',
             'url': 'https://nageshpolu.com/post-' + str(i),
             'content': 'untrusted-full-body-do-not-send' * 500}
            for i in range(140)
        ]
        summaries = agent.review_post_summaries(history)
        self.assertEqual(len(summaries), 100)
        self.assertEqual(summaries[0]['title'], 'Topic 0')
        self.assertEqual(summaries[-1]['title'], 'Topic 99')
        self.assertTrue(all(set(p) == {'title', 'published', 'url'} for p in summaries))
        self.assertNotIn('untrusted-full-body-do-not-send', json.dumps(summaries))

    def test_modest_1129_word_overshoot_trims_only_complete_sentences(self):
        sources = {'https://news.sap.com/a': 'Verified evidence',
                   'https://news.sap.com/b': 'Verified supporting evidence'}
        unit = 'One concrete sentence has precise evidence and useful advice for practitioners.'
        paragraphs = [
            {'heading': 'Check ' + str(i), 'text': ' '.join([unit] * 16),
             'source_urls': [list(sources)[i % 2]]} for i in range(7)
        ]
        article = {'title': 'Exact reviewed title',
                   'description': 'Evidence-backed analysis',
                   'paragraphs': paragraphs}
        _, before = agent.validate_article_structure(article, sources)
        self.assertGreater(before, 1100)
        self.assertLessEqual(before, 1350)
        revised = agent.trim_minor_article_overshoot(article, sources)
        cited, after = agent.validate_article_structure(revised, sources)
        self.assertTrue(600 <= after <= 1100)
        self.assertEqual(set(cited), set(sources))
        self.assertEqual(len(revised['paragraphs']), len(article['paragraphs']))
        self.assertEqual(revised['title'], article['title'])
        self.assertEqual(article['paragraphs'], paragraphs)
        self.assertTrue(all(p['text'].endswith('.') for p in revised['paragraphs']))
        self.assertFalse(agent.review_passes({}))  # Trimming cannot approve a post.

    def test_excessive_overshoot_does_not_skip_editorial_repair(self):
        sources = {'https://news.sap.com/a': 'Verified evidence'}
        article = {'title':'Topic', 'description':'Evidence',
                   'paragraphs': [{
                       'heading': 'Check', 'source_urls': list(sources),
                       'text': ('Long unchecked sentence carries no safe breakpoint ' * 220)
                   }]}
        before = article['paragraphs'][0]['text']
        revised = agent.trim_minor_article_overshoot(article, sources)
        self.assertEqual(revised['paragraphs'][0]['text'], before)

    def test_groq_draft_and_review_use_distinct_models(self):
        import json
        observed = []
        def fake_http(url, method='GET', data=None, headers=None, timeout=30):
            observed.append((data['model'], data.get('reasoning_format'),
                             data.get('include_reasoning')))
            return json.dumps({'choices': [{'finish_reason': 'stop',
                                           'message': {'content': '{"ok": true}'}}]}).encode()
        with patch.dict(agent.os.environ, {'GROQ_API_KEY': 'test'}, clear=False), \
             patch.object(agent, 'http', side_effect=fake_http), \
             patch.object(agent, '_record_gemini_attempt'):
            self.assertEqual(agent._groq_generate('draft', {}, 'draft'), {'ok': True})
            self.assertEqual(agent._groq_generate('review', {}, 'review'), {'ok': True})
        self.assertEqual(observed, [
            ('openai/gpt-oss-20b', None, False),
            ('openai/gpt-oss-120b', None, False)])

    def test_groq_invalid_request_classification_redacts_message(self):
        import io
        import json
        import urllib.error
        url = 'https://api.groq.com/openai/v1/chat/completions'
        body = {'error': {'type': 'invalid_request_error',
                          'message': 'reasoning_format is incompatible: sensitive-article-text'}}
        failure = urllib.error.HTTPError(
            url, 400, 'Bad Request', {'Content-Type': 'application/json'},
            io.BytesIO(json.dumps(body).encode()))
        with patch.object(agent.urllib.request, 'urlopen', side_effect=failure):
            with self.assertRaisesRegex(RuntimeError, 'HTTP 400 \\(reasoning_json_compatibility\\)') as exc:
                agent.http(url, 'POST', {'model': 'test'},
                           {'Authorization': 'Bearer secret-do-not-log'})
        self.assertNotIn('sensitive-article-text', str(exc.exception))
        self.assertNotIn('secret-do-not-log', str(exc.exception))

    def test_groq_org_permission_error_is_safe_and_actionable(self):
        import io
        import json
        import urllib.error
        url = 'https://api.groq.com/openai/v1/chat/completions'
        response = {'error': {'code': 'model_permission_blocked_org',
                              'message': 'Sensitive untrusted provider response'}}
        failure = urllib.error.HTTPError(url, 403, 'Forbidden', {},
                                        io.BytesIO(json.dumps(response).encode()))
        with patch.object(agent.urllib.request, 'urlopen', side_effect=failure):
            with self.assertRaisesRegex(RuntimeError, 'HTTP 403 \(model_permission_blocked_org\)') as captured:
                agent.http(url, 'POST', {'model': 'test'},
                           {'Authorization': 'Bearer secret-do-not-log'})
        self.assertNotIn('secret-do-not-log', str(captured.exception))
        self.assertNotIn('Sensitive untrusted', str(captured.exception))

    def test_groq_requests_send_explicit_user_agent(self):
        import io
        import urllib.error
        url = 'https://api.groq.com/openai/v1/chat/completions'
        denied = urllib.error.HTTPError(url, 403, 'Forbidden',
                                         {'Content-Type': 'text/html'},
                                         io.BytesIO(b'Forbidden'))
        with patch.object(agent.urllib.request, 'urlopen', side_effect=denied) as request_mock:
            with self.assertRaisesRegex(RuntimeError, 'HTTP 403'):
                agent.http(url, 'POST', {'model': 'test'},
                           {'Authorization': 'Bearer fake-test-secret'})
        req = request_mock.call_args.args[0]
        self.assertEqual(req.get_header('User-agent'),
                         'BloggerV2/1.0 (+https://nageshpolu.com)')
        self.assertEqual(req.get_header('Accept'), 'application/json')

    def test_groq_failure_is_visible_when_gemini_quota_exhausts(self):
        with patch.dict(agent.os.environ, {'GROQ_API_KEY': 'test'}, clear=False), \
             patch.object(agent, '_groq_generate',
                          side_effect=RuntimeError('api.groq.com HTTP 403 (permission_denied)')), \
             patch.object(agent, '_gemini_interaction',
                          side_effect=RuntimeError('HTTP 429 quota exhausted')), \
             patch.object(agent.time, 'sleep'):
            with self.assertRaisesRegex(RuntimeError, 'Groq also failed: .*HTTP 403'):
                agent.gemini('test', 'morning', {}, 'review')

    def test_short_editorial_revision_is_expanded_then_independently_reviewed(self):
        sources = {'https://help.sap.com/a': 'Verified SAP source A',
                   'https://help.sap.com/b': 'Verified SAP source B'}
        def make_words(n):
            return {
                'title': 'SuccessFactors Practical Release Verification',
                'description': 'Technical analysis of verified release evidence',
                'event_date': '2026-11-05',
                'paragraphs': [{'heading': 'Architecture verification',
                                'text': 'verified ' * n,
                                'source_urls': list(sources)}],
            }
        initial, too_short, restored = make_words(670), make_words(480), make_words(765)
        review_base = {'quality': 88, 'seo': 86, 'geo': 89,
                       'evidence': 'HIGH', 'supported': True, 'duplicate': False,
                       'topical': True, 'fresh': True}
        passed = dict(review_base, quality=95, seo=90, geo=90)
        calls = {'review': 0, 'repair': 0}
        def generate(prompt, slot, schema, purpose='draft', search=False):
            if purpose == 'review':
                calls['review'] += 1
                return review_base if calls['review'] == 1 else passed
            if purpose == 'repair':
                calls['repair'] += 1
                return too_short if calls['repair'] == 1 else restored
            return initial
        with (tempfile.TemporaryDirectory() as directory,
              patch.object(agent, 'REPORT', Path(directory)),
              patch.object(agent, 'public_research', return_value=(sources, 2)),
              patch.object(agent, 'gemini', side_effect=generate)):
            article, editorial = agent.make_article(
                'morning', datetime.fromisoformat('2026-11-05T08:00:00+00:00'), [])
        self.assertEqual(article['paragraphs'][0]['text'].count('verified'), 765)
        self.assertEqual(editorial['quality'], 95)
        self.assertEqual(calls, {'review': 2, 'repair': 2})

    def test_editorial_length_repairs_fail_closed_after_two_attempts(self):
        sources = {'https://help.sap.com/a': 'Verified source A',
                   'https://help.sap.com/b': 'Verified source B'}
        short = {
            'title': 'SAP SuccessFactors Practitioner Verification',
            'description': 'Evidence based technical review',
            'event_date': '2026-11-05',
            'paragraphs': [{'heading': 'Practical architecture',
                            'text': 'verified ' * 450,
                            'source_urls': list(sources)}],
        }
        with patch.object(agent, 'gemini', return_value=short) as generate:
            with self.assertRaisesRegex(RuntimeError, 'after 2 bounded repairs: 454 words'):
                agent.repair_editorial_revision_length(
                    short, sources, '{}', 'morning',
                    datetime.fromisoformat('2026-11-05T08:00:00+00:00'), 2, 2)
        self.assertEqual(generate.call_count, 2)

    def test_editorial_revision_requires_second_independent_pass(self):
        sources = {'https://help.sap.com/a': 'Verified source A',
                   'https://help.sap.com/b': 'Verified source B'}
        article = {
            'title': 'New SuccessFactors Integration Decisions',
            'description': 'Practical implementation priorities grounded in the sources',
            'event_date': '2026-11-05',
            'paragraphs': [{'heading': 'Implementation checks', 'text': 'verified ' * 650,
                            'source_urls': list(sources)}],
        }
        low = {'quality': 90, 'seo': 85, 'geo': 90, 'evidence': 'HIGH',
               'supported': True, 'duplicate': False, 'topical': True, 'fresh': True}
        good = dict(low, quality=95, seo=90)
        calls = {'review': 0, 'repair': 0}
        def fake_generate(prompt, slot, schema, purpose='draft', search=False):
            if purpose == 'review':
                calls['review'] += 1
                return low if calls['review'] == 1 else good
            if purpose == 'repair':
                calls['repair'] += 1
            return article
        with (tempfile.TemporaryDirectory() as directory,
              patch.object(agent, 'REPORT', Path(directory)),
              patch.object(agent, 'public_research', return_value=(sources, 2)),
              patch.object(agent, 'gemini', side_effect=fake_generate)):
            result, review = agent.make_article(
                'morning', datetime.fromisoformat('2026-11-05T08:00:00+00:00'), [])
        self.assertEqual(review['quality'], 95)
        self.assertEqual(calls, {'review': 2, 'repair': 1})

    def test_editorial_revision_allows_one_final_bounded_repair(self):
        sources = {'https://help.sap.com/a': 'Verified source A',
                   'https://help.sap.com/b': 'Verified source B'}
        article = {
            'title': 'SuccessFactors Release Verification',
            'description': 'Practical release verification grounded in primary evidence',
            'event_date': '2026-11-05',
            'paragraphs': [{'heading': 'Verification',
                            'text': 'verified ' * 650,
                            'source_urls': list(sources)}],
        }
        low = {'quality': 90, 'seo': 90, 'geo': 90, 'evidence': 'HIGH',
               'supported': True, 'duplicate': False, 'topical': True, 'fresh': True}
        good = dict(low, quality=95)
        calls = {'review': 0, 'repair': 0}
        def fake_generate(prompt, slot, schema, purpose='draft', search=False):
            if purpose == 'review':
                calls['review'] += 1
                return good if calls['review'] == 3 else low
            if purpose == 'repair':
                calls['repair'] += 1
            return article
        with (tempfile.TemporaryDirectory() as directory,
              patch.object(agent, 'REPORT', Path(directory)),
              patch.object(agent, 'public_research', return_value=(sources, 2)),
              patch.object(agent, 'gemini', side_effect=fake_generate)):
            result, review = agent.make_article(
                'morning', datetime.fromisoformat('2026-11-05T08:00:00+00:00'), [])
        self.assertEqual(review['quality'], 95)
        self.assertEqual(calls, {'review': 3, 'repair': 2})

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

    def test_quota_429_never_calls_legacy_generate_content(self):
        # Force Gemini-only behavior: a healthy configured Groq reviewer
        # correctly returns before the Gemini quota path is exercised.
        with patch.dict(agent.os.environ, {'GROQ_API_KEY': ''}, clear=False), \
             patch.object(agent, '_gemini_interaction',
                          side_effect=RuntimeError('HTTP 429 quota exhausted')) as interaction, \
             patch.object(agent, '_gemini_generate_content') as legacy, \
             patch.object(agent.time, 'sleep'):
            with self.assertRaisesRegex(RuntimeError, 'quota exhausted'):
                agent.gemini('test', 'morning', {}, 'review')
            self.assertGreaterEqual(interaction.call_count, 2)
            legacy.assert_not_called()

    def test_short_draft_uses_second_bounded_repair(self):
        url1 = 'https://help.sap.com/a'
        url2 = 'https://help.sap.com/b'
        def article_with_words(n):
            return {
                'title': 'New SuccessFactors Configuration',
                'description': 'A supported implementation guide',
                'event_date': '2026-11-03',
                'paragraphs': [
                    {'heading': 'Implementation', 'text': 'verified ' * (n // 2),
                     'source_urls': [url1]},
                    {'heading': 'Validation', 'text': 'verified ' * (n - n // 2),
                     'source_urls': [url2]},
                ],
            }
        draft = article_with_words(557)
        repair1 = article_with_words(586)
        repair2 = article_with_words(720)
        review = dict(quality=95, seo=90, geo=90, evidence='HIGH',
                      supported=True, duplicate=False, topical=True, fresh=True)
        calls = []
        def fake_gemini(prompt, slot, schema, purpose='draft', search=False):
            calls.append(purpose)
            if purpose == 'draft':
                return draft
            if purpose == 'repair':
                return repair1 if calls.count('repair') == 1 else repair2
            return review
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(agent, 'REPORT', Path(directory)), \
             patch.object(agent, 'public_research',
                          return_value=({url1: 'Evidence one', url2: 'Evidence two'}, 2)), \
             patch.object(agent, 'gemini', side_effect=fake_gemini):
            article, result = agent.make_article(
                'morning', datetime.fromisoformat('2026-11-03T12:00:00+00:00'), [])
            self.assertEqual(calls, ['draft', 'repair', 'repair', 'review'])
            self.assertEqual(len(' '.join(p['text'] for p in article['paragraphs']).split()), 720)

if __name__ == '__main__':
    unittest.main()

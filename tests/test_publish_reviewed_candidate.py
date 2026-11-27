"""The generic reviewed-candidate publisher must fail closed on every gate."""
import json
import os
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

import agent
import publish_reviewed_candidate as prc

URL = 'https://www.anthropic.com/research/example'
BODY = ('Example engineering post. The service handled 1,800 requests and cut CPU by 70%. '
        'Median latency fell by about 20%. ') * 40


def candidate(**over):
    para = ' '.join(['The team reports that the service handled 1,800 requests per second '
                     'and cut CPU by 70% in production, according to the source.'] * 8)
    lead = 'The source reports that the service handled 1,800 requests and cut CPU by 70% in production.'
    item = {'date': '2026-11-28', 'slot': 'evening', 'kind': 'news',
            'title': 'Example Lab Cuts Service CPU By 70% In Production Rewrite',
            'description': 'A first-party engineering post reports 70% lower CPU use and 1,800 requests in a production service rewrite, with practical lessons for engineering teams.',
            'paragraphs': [{'heading': 'Section %d' % i,
                            'text': lead if i == 0 else para, 'source_urls': [URL]}
                           for i in range(5)]}
    item.update(over)
    return item


APPROVED = {'quality': 97, 'seo': 96, 'geo': 94, 'evidence': 'HIGH', 'supported': True,
            'topical': True, 'fresh': True, 'duplicate': False, 'reasons': []}


class ReviewedCandidateTests(unittest.TestCase):
    def run_gate(self, item=None, published=date(2026, 11, 27), review=None, history=(), body=BODY):
        item = item or candidate()
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'c.json'
            path.write_text(json.dumps(item))
            now = datetime(2026, 11, 28, 16, 0, tzinfo=timezone.utc)
            with patch.dict(os.environ, {'CANDIDATE_FILE': str(path)}), \
                    patch.object(agent, 'source_page', return_value=('<html>x</html>', body)), \
                    patch.object(agent, 'publication_date', return_value=published), \
                    patch.object(agent, 'gemini', return_value=review or APPROVED) as g:
                fn = prc.reviewed_candidate_factory('2026-11-28', 'evening')
                return fn('evening', now, list(history)), g

    def test_valid_candidate_is_reviewed(self):
        (art, review), g = self.run_gate()
        self.assertEqual(review, APPROVED)
        self.assertIn('LIVE SOURCE EVIDENCE', g.call_args.args[0])

    def test_figure_not_in_source_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, 'not present in sources'):
            self.run_gate(body='Example engineering post about 1,800 requests. ' * 40)

    def test_stale_news_source_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, 'freshness'):
            self.run_gate(published=date(2026, 11, 20))

    def test_howto_allows_older_source(self):
        (art, review), _ = self.run_gate(item=candidate(kind='howto'), published=date(2026, 10, 20))
        self.assertEqual(review, APPROVED)

    def test_rejected_review_never_publishes(self):
        with self.assertRaisesRegex(RuntimeError, 'review rejected'):
            self.run_gate(review=dict(APPROVED, supported=False, quality=80))

    def test_wrong_date_or_slot_and_duplicates_fail(self):
        with self.assertRaisesRegex(RuntimeError, 'does not match'):
            self.run_gate(item=candidate(date='2026-11-27'))
        with self.assertRaisesRegex(RuntimeError, 'Duplicate'):
            self.run_gate(history=[{'title': candidate()['title']}])

    def test_too_many_or_missing_sources_fail(self):
        item = candidate()
        for p in item['paragraphs']:
            p['source_urls'] = []
        with self.assertRaisesRegex(RuntimeError, 'between 1 and'):
            self.run_gate(item=item)

    def test_geo_structure_rules_fail_closed(self):
        long_lead = candidate()
        long_lead['paragraphs'][0]['text'] = ' '.join(['word'] * 120) + ' 70% 1,800 reports'
        with self.assertRaisesRegex(RuntimeError, 'Opening section'):
            self.run_gate(item=long_lead)
        with self.assertRaisesRegex(RuntimeError, 'Title longer'):
            self.run_gate(item=candidate(title='X' * 80))
        dup = candidate()
        dup['paragraphs'][1]['heading'] = dup['paragraphs'][0]['heading']
        with self.assertRaisesRegex(RuntimeError, 'distinct'):
            self.run_gate(item=dup)

    def test_unapproved_host_is_rejected_by_agent_allowlist(self):
        with self.assertRaises(RuntimeError):
            agent.source_page('https://example.com/post', 'evening')


if __name__ == '__main__':
    unittest.main()

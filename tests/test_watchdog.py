"""Regression coverage for delayed GitHub Actions watchdog execution."""
import unittest
from unittest.mock import MagicMock
from datetime import datetime
from unittest.mock import patch
import watchdog


class WatchdogSchedulingTests(unittest.TestCase):
    def test_delayed_morning_job_still_checks_morning(self):
        # 13:43 UTC is 14:43 CET. Previously the watchdog silently passed.
        self.assertEqual(
            watchdog.expected_slot(datetime.fromisoformat('2026-11-02T13:43:00+00:00')),
            'morning')

    def test_delayed_evening_job_still_checks_evening(self):
        self.assertEqual(
            watchdog.expected_slot(datetime.fromisoformat('2026-11-02T18:47:00+00:00')),
            'evening')

    def test_no_slot_before_morning_grace_period(self):
        self.assertIsNone(
            watchdog.expected_slot(datetime.fromisoformat('2026-11-02T06:14:00+00:00')))

    def test_evening_detected_five_minutes_after_deadline(self):
        # Real Nov 24 17:06 CET watchdog must fail a missing evening slot.
        self.assertEqual(
            watchdog.expected_slot(datetime.fromisoformat('2026-11-24T16:04:00+00:00')),
            'morning')
        self.assertEqual(
            watchdog.expected_slot(datetime.fromisoformat('2026-11-24T16:06:00+00:00')),
            'evening')
        self.assertEqual(
            watchdog.due_checks(datetime.fromisoformat('2026-11-24T16:06:00+00:00')),
            [('morning', '2026-11-24'), ('evening', '2026-11-24')])

    def test_dst_summer_slots_remain_local_time_aware(self):
        self.assertEqual(
            watchdog.expected_slot(datetime.fromisoformat('2026-09-07T05:15:00+00:00')),
            'morning')
        self.assertEqual(
            watchdog.expected_slot(datetime.fromisoformat('2026-09-07T15:05:00+00:00')),
            'evening')

    def test_overdue_slot_invokes_real_verification(self):
        now = datetime.fromisoformat('2026-11-02T13:43:00+00:00')
        with patch.object(watchdog, 'Blogger') as blog, \
             patch.object(watchdog, 'verify_slot', return_value={'status': 'COMPLETE'}) as verify, \
             patch.object(watchdog, 'REPORT') as report, \
             patch.object(watchdog, 'datetime') as clock:
            clock.now.return_value = now
            report.mkdir.return_value = None
            watchdog.main()
            verify.assert_called_once_with(blog.return_value, 'morning', now, '2026-11-02')


    def test_after_midnight_delayed_watchdog_verifies_previous_evening(self):
        # The Nov 2 evening job actually arrived at 00:12 CET on Nov 3.
        now = datetime.fromisoformat('2026-11-02T23:12:25+00:00')
        with patch.object(watchdog, 'Blogger') as blog, \
             patch.object(watchdog, 'verify_slot', return_value={'status': 'COMPLETE'}) as verify, \
             patch.object(watchdog, 'REPORT') as report, \
             patch.object(watchdog, 'datetime') as clock:
            clock.now.return_value = now
            report.mkdir.return_value = None
            watchdog.main()
            self.assertEqual(verify.call_count, 2)
            self.assertEqual([c.args[1:] for c in verify.call_args_list], [('morning', now, '2026-11-02'), ('evening', now, '2026-11-02')])

    def test_after_midnight_missing_post_is_not_a_green_noop(self):
        now = datetime.fromisoformat('2026-11-02T23:12:25+00:00')
        with patch.object(watchdog, 'Blogger'), \
             patch.object(watchdog, 'verify_slot', side_effect=RuntimeError('evening SLA missed')), \
             patch.object(watchdog, 'datetime') as clock:
            clock.now.return_value = now
            with self.assertRaisesRegex(RuntimeError, 'evening SLA missed'):
                watchdog.main()

    def test_both_due_slots_checked_even_if_evening_exists(self):
        now = datetime.fromisoformat('2026-11-03T21:13:00+00:00')
        self.assertEqual(watchdog.due_checks(now),
                         [('morning', '2026-11-03'), ('evening', '2026-11-03')])

    def test_missing_morning_does_not_hide_evening_result(self):
        now = datetime.fromisoformat('2026-11-03T21:13:00+00:00')
        with patch.object(watchdog, 'Blogger') as blog, \
             patch.object(watchdog, 'verify_slot', side_effect=[
                 RuntimeError('morning missing'),
                 {'status': 'COMPLETE', 'slot': 'evening'}]) as verify, \
             patch.object(watchdog, 'REPORT') as report, \
             patch.object(watchdog, 'datetime') as clock:
            clock.now.return_value = now
            with self.assertRaisesRegex(RuntimeError, 'morning missing'):
                watchdog.main()
            self.assertEqual(verify.call_count, 2)
            self.assertEqual(report.__truediv__.call_count, 2)

    def test_public_429_is_blocked_not_missing_publication(self):
        now = datetime.fromisoformat('2026-11-05T13:24:00+00:00')
        post = {'id':'123', 'status':'LIVE',
                'url':'https://www.nageshpolu.com/2026/11/test.html',
                'title':'Test SAP Release'}
        blog = MagicMock()
        blog.posts.return_value = [post]
        blog.call.return_value = post
        with patch.object(watchdog,'http',side_effect=RuntimeError('www.nageshpolu.com HTTP 429')):
            with self.assertRaises(watchdog.PublicVerificationBlocked) as caught:
                watchdog.verify_slot(blog,'morning',now,'2026-11-05')
        self.assertEqual(caught.exception.post_id,'123')
        self.assertIn('Blogger API confirms LIVE',str(caught.exception))

    def test_api_live_public_429_is_degraded_not_publication_failure(self):
        now = datetime.fromisoformat('2026-11-05T13:24:00+00:00')
        blocked = watchdog.PublicVerificationBlocked('HTTP 429', post_id='123',
            url='https://www.nageshpolu.com/a.html', title='Article', label='v2-2026-11-05-morning')
        with patch.object(watchdog, 'Blogger'), \
             patch.object(watchdog, 'due_checks', return_value=[('morning','2026-11-05')]), \
             patch.object(watchdog, 'verify_slot', side_effect=blocked), \
             patch.object(watchdog, 'REPORT') as report, \
             patch.object(watchdog, 'datetime') as clock:
            clock.now.return_value = now
            watchdog.main()  # No exception: API-confirmed LIVE, HTML still unverified.
            self.assertTrue(report.__truediv__.called)

    def test_mixed_missing_publication_and_429_still_fails(self):
        now = datetime.fromisoformat('2026-11-05T21:24:00+00:00')
        blocked = watchdog.PublicVerificationBlocked('HTTP 429', post_id='123',
            url='https://www.nageshpolu.com/a.html', title='Article', label='v2-2026-11-05-morning')
        with patch.object(watchdog, 'Blogger'), \
             patch.object(watchdog, 'due_checks', return_value=[('morning','2026-11-05'),('evening','2026-11-05')]), \
             patch.object(watchdog, 'verify_slot', side_effect=[blocked, RuntimeError('evening missing')]), \
             patch.object(watchdog, 'REPORT'), \
             patch.object(watchdog, 'datetime') as clock:
            clock.now.return_value = now
            with self.assertRaisesRegex(RuntimeError, 'evening missing'):
                watchdog.main()

    def test_public_html_wrong_title_still_fails(self):
        now = datetime.fromisoformat('2026-11-05T13:24:00+00:00')
        post = {'id':'123', 'status':'LIVE',
                'url':'https://www.nageshpolu.com/2026/11/test.html',
                'title':'Exact SAP Headline'}
        blog=MagicMock()
        blog.posts.return_value=[post]
        blog.call.return_value=post
        with patch.object(watchdog,'http',return_value=b'<html>Different article</html>'):
            with self.assertRaisesRegex(RuntimeError,'does not contain exact title'):
                watchdog.verify_slot(blog,'morning',now,'2026-11-05')


if __name__ == '__main__':
    unittest.main()

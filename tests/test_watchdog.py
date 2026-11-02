"""Regression coverage for delayed GitHub Actions watchdog execution."""
import unittest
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

    def test_evening_not_due_before_grace_period(self):
        self.assertEqual(
            watchdog.expected_slot(datetime.fromisoformat('2026-11-02T16:14:00+00:00')),
            'morning')
        self.assertEqual(
            watchdog.expected_slot(datetime.fromisoformat('2026-11-02T16:15:00+00:00')),
            'evening')

    def test_dst_summer_slots_remain_local_time_aware(self):
        self.assertEqual(
            watchdog.expected_slot(datetime.fromisoformat('2026-09-07T05:15:00+00:00')),
            'morning')
        self.assertEqual(
            watchdog.expected_slot(datetime.fromisoformat('2026-09-07T15:15:00+00:00')),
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
            verify.assert_called_once_with(blog.return_value, 'morning', now)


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
            verify.assert_called_once_with(blog.return_value, 'evening', now, '2026-11-02')

    def test_after_midnight_missing_post_is_not_a_green_noop(self):
        now = datetime.fromisoformat('2026-11-02T23:12:25+00:00')
        with patch.object(watchdog, 'Blogger'), \
             patch.object(watchdog, 'verify_slot', side_effect=RuntimeError('evening SLA missed')), \
             patch.object(watchdog, 'datetime') as clock:
            clock.now.return_value = now
            with self.assertRaisesRegex(RuntimeError, 'evening SLA missed'):
                watchdog.main()


if __name__ == '__main__':
    unittest.main()

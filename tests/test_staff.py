import unittest
from datetime import datetime, timezone
from staff.telemetry import collect

class StaffTelemetryTests(unittest.TestCase):
    def test_latest_status_and_sanitized_url(self):
        payload = {'workflow_runs': [
            {'id': 42, 'name': 'Content Agent V3 Publisher', 'status': 'completed',
             'conclusion': 'failure', 'event': 'schedule', 'created_at': '2026-11-04T07:00:00Z',
             'secrets': 'NEVER EXPOSE'},
            {'id': 41, 'name': 'Content Agent V3 Publisher', 'status': 'completed',
             'conclusion': 'success', 'event': 'schedule', 'created_at': '2026-11-03T07:00:00Z'},
            {'id': 40, 'name': 'Unrelated workflow', 'status': 'completed',
             'conclusion': 'success'},
        ]}
        result = collect(payload, datetime(2026, 11, 4, tzinfo=timezone.utc))
        self.assertEqual(len(result['runs']), 2)
        self.assertEqual(result['latest']['Content Agent V3 Publisher']['conclusion'], 'failure')
        self.assertNotIn('NEVER EXPOSE', str(result))
        self.assertEqual(result['runs'][0]['url'],
                         'https://github.com/NageshPolu/BloggerV2/actions/runs/42')

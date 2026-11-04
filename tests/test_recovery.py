import unittest
from staff.recovery import recommendations

class RecoveryTests(unittest.TestCase):
    def test_failed_publisher_recommends_not_executes(self):
        actions = recommendations({'latest': {'Content Agent V3 Publisher': {
            'conclusion': 'failure', 'url': 'https://github.com/example/run'}}})
        self.assertEqual(len(actions), 1)
        self.assertFalse(actions[0]['auto_executed'])
        self.assertIn('idempotency', actions[0]['action'])

import unittest
from staff.watchdog_failure_gate import classify_reports


class WatchdogFailureGateTests(unittest.TestCase):
    def test_public_429_live_post_prevents_duplicate_recovery(self):
        self.assertEqual(classify_reports([{
            'status':'BLOCKED', 'reason':'PUBLIC_HTTP_429',
            'verified_by_blogger_api':True, 'public_html_verified':False,
            'post_id':'12345','url':'https://www.nageshpolu.com/2026/11/a.html'
        }]), 'PUBLIC_VERIFICATION_BLOCKED')

    def test_missing_publication_permits_guarded_recovery(self):
        self.assertEqual(classify_reports([{
            'status':'FAIL','error':'no Blogger post exists'
        }]), 'PUBLISHING_RECOVERY_ALLOWED')

    def test_mixed_missing_and_rate_limited_permits_guarded_recovery(self):
        self.assertEqual(classify_reports([{
            'status':'BLOCKED','reason':'PUBLIC_HTTP_429',
            'verified_by_blogger_api':True,'public_html_verified':False,
            'post_id':'1','url':'https://www.nageshpolu.com/a.html'
        }, {'status':'FAIL','error':'evening missing'}]),'PUBLISHING_RECOVERY_ALLOWED')

    def test_no_evidence_fails_closed(self):
        self.assertEqual(classify_reports([]),'EVIDENCE_UNAVAILABLE')

    def test_unverified_429_fails_closed(self):
        self.assertEqual(classify_reports([{
            'status':'BLOCKED','reason':'PUBLIC_HTTP_429',
            'verified_by_blogger_api':False,'public_html_verified':False,
            'post_id':'1','url':'https://www.nageshpolu.com/a.html'
        }]),'EVIDENCE_UNAVAILABLE')


if __name__ == '__main__':
    unittest.main()

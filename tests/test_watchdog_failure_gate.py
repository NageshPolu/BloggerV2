import unittest
from unittest.mock import patch
from staff.watchdog_failure_gate import classify_reports, reports_from_job_logs, SafeGitHubRedirect


class WatchdogFailureGateTests(unittest.TestCase):
    def test_only_exact_missing_evening_slot_is_selected(self):
        from staff.watchdog_failure_gate import missing_slot_targets
        date = '2026-11-25'
        reports = [
            {'status':'BLOCKED', 'slot':'morning', 'date':date,
             'reason':'PUBLIC_HTTP_429', 'verified_by_blogger_api':True,
             'post_id':'1234', 'url':'https://www.nageshpolu.com/a.html',
             'public_html_verified':False},
            {'status':'FAIL', 'slot':'evening', 'date':date,
             'error':'evening SLA missed: no Blogger post exists for v2-2026-11-25-evening'},
        ]
        self.assertEqual(missing_slot_targets(reports), (date, ['evening']))

    def test_both_genuinely_missing_slots_prioritize_evening(self):
        from staff.watchdog_failure_gate import missing_slot_targets
        date = '2026-11-25'
        reports = [
            {'status':'FAIL','slot':slot,'date':date,
             'error':f'{slot} SLA missed: no Blogger post exists for v2-{date}-{slot}'}
            for slot in ('morning','evening')]
        self.assertEqual(missing_slot_targets(reports), (date, ['evening','morning']))

    def test_public_html_wrong_title_or_inconsistent_dates_never_trigger_repost(self):
        from staff.watchdog_failure_gate import missing_slot_targets
        self.assertIsNone(missing_slot_targets([
            {'status':'FAIL','slot':'morning','date':'2026-11-25',
             'error':'morning public verification failed: wrong title'}
        ]))
        self.assertIsNone(missing_slot_targets([
            {'status':'FAIL','slot':'evening','date':'2026-11-24',
             'error':'evening SLA missed: no Blogger post exists for v2-2026-11-24-evening'},
            {'status':'FAIL','slot':'morning','date':'2026-11-25',
             'error':'morning SLA missed: no Blogger post exists for v2-2026-11-25-morning'},
        ]))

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

    def test_log_fallback_uses_exact_failed_verify_job(self):
        import json
        jobs = json.dumps({'jobs':[{'id': 42, 'name':'verify', 'conclusion':'failure', 'run_id':123}]}).encode()
        logs = b'2026-11-08T02:37:51Z {"status":"BLOCKED","reason":"PUBLIC_HTTP_429","slot":"morning","post_id":"12345","url":"https://www.nageshpolu.com/a.html","verified_by_blogger_api":true,"public_html_verified":false}\\n'
        with patch('staff.watchdog_failure_gate.api_get', side_effect=[jobs, logs]):
            reports = reports_from_job_logs('123', 'token')
        self.assertEqual(classify_reports(reports), 'PUBLIC_VERIFICATION_BLOCKED')

    def test_log_fallback_refuses_missing_evidence(self):
        import json
        jobs = json.dumps({'jobs':[{'id': 42, 'name':'verify', 'conclusion':'failure', 'run_id':123}]}).encode()
        with patch('staff.watchdog_failure_gate.api_get', side_effect=[jobs, b'No verification report']):
            with self.assertRaises(RuntimeError):
                reports_from_job_logs('123', 'token')

    def test_signed_redirect_strips_api_authorization(self):
        import urllib.request
        req = urllib.request.Request('https://api.github.com/repos/example/actions/artifacts/1/zip', headers={'Authorization':'Bearer secret', 'Cookie':'session=secret'})
        redirected = SafeGitHubRedirect().redirect_request(req, None, 302, 'Found', {}, 'https://results-receiver.actions.githubusercontent.com/archive.zip')
        self.assertFalse(any(k.lower() in ('authorization', 'cookie') for k in redirected.headers))

    def test_same_host_redirect_retains_api_authorization(self):
        import urllib.request
        req = urllib.request.Request('https://api.github.com/start', headers={'Authorization':'Bearer secret'})
        redirected = SafeGitHubRedirect().redirect_request(req, None, 302, 'Found', {}, 'https://api.github.com/next')
        self.assertTrue(any(k.lower() == 'authorization' for k in redirected.headers))

    def test_non_https_redirect_refused(self):
        import urllib.request
        req = urllib.request.Request('https://api.github.com/start', headers={'Authorization':'Bearer secret'})
        with self.assertRaises(RuntimeError):
            SafeGitHubRedirect().redirect_request(req, None, 302, 'Found', {}, 'http://example.com/unsafe')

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

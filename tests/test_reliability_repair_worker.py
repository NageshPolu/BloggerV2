import unittest
from staff.reliability_repair_worker import candidate_patch, classify_incident


class ReliabilityRepairWorkerTests(unittest.TestCase):
    def test_public_rate_limit_never_proposes_repair(self):
        self.assertEqual(classify_incident([{
            'status':'BLOCKED','reason':'PUBLIC_HTTP_429',
            'verified_by_blogger_api':True,'public_html_verified':False,
            'post_id':'123','url':'https://www.nageshpolu.com/a.html'
        }]),'PUBLIC_SITE_RATE_LIMIT')

    def test_real_missing_post_routes_to_existing_guard(self):
        self.assertEqual(classify_incident([{
            'status':'FAIL','error':'no Blogger post'
        }]),'MISSING_POST_GUARDED_RECOVERY')

    def test_unknown_evidence_fails_closed(self):
        self.assertEqual(classify_incident([]),'INSUFFICIENT_EVIDENCE')

    def test_allowlisted_groq_forwarding_patch(self):
        src='env:\n      GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}\n'
        changed=candidate_patch('.github/workflows/auto-recovery.yml',src,
                                'MISSING_GROQ_FORWARDING')
        self.assertIn('GROQ_API_KEY',changed)
        self.assertIsNone(candidate_patch('.github/workflows/auto-recovery.yml',
                                         changed,'MISSING_GROQ_FORWARDING'))

    def test_allowlisted_actions_read_patch(self):
        src='permissions:\n  contents: read\n'
        self.assertIn('  actions: read',candidate_patch(
            '.github/workflows/staff-dashboard.yml',src,'MISSING_ACTIONS_READ'))

    def test_arbitrary_code_path_is_never_patchable(self):
        self.assertIsNone(candidate_patch('agent.py','danger',
                                         'MISSING_GROQ_FORWARDING'))


if __name__ == '__main__':
    unittest.main()

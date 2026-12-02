import unittest
import publisher_guard
import agent
from unittest import mock


class PublisherGuardTests(unittest.TestCase):
    def test_official_feature_sources_change_across_research_variants(self):
        seen = [agent.sap_feature_topic_candidates(i) for i in range(5)]
        self.assertEqual(len({bundle[0] for bundle in seen}), 5)
        self.assertIn('/japan/2026/11/1125_js-corp-sap-successfactors-hr-payroll-go-live/', seen[0][0])
        self.assertIn('/japan/2025/05/0530_js-adopts-sap-successfactors-for-hr-digital-transformation/', seen[0][1])
        self.assertTrue(all(len(bundle) == 2 for bundle in seen))
        self.assertTrue(all(url.startswith('https://news.sap.com/')
                            for bundle in seen for url in bundle))
        self.assertTrue(all(agent.allowed_url(url, 'morning')
                            for bundle in seen for url in bundle))

    def test_unreadable_official_feature_pair_tries_new_pair_without_bypass(self):
        history = []
        attempts = []
        def generate(slot, now, recent):
            import os
            variant = int(os.environ['BLOGGER_RESEARCH_VARIANT'])
            attempts.append(variant)
            if variant == 0:
                raise RuntimeError('Fewer than 2 readable primary source(s) discovered from approved publisher discovery.')
            return {'title': 'Verified distinct topic'}, {'quality': 97}
        article, review = publisher_guard.generate_unique_article(
            generate, 'morning', None, history, max_candidates=3)
        self.assertEqual(attempts, [0, 1])
        self.assertEqual(article['title'], 'Verified distinct topic')
        self.assertEqual(review['quality'], 97)

    def test_unreadable_official_sources_fail_closed_after_variants(self):
        def generate(slot, now, recent):
            raise RuntimeError('Fewer than 2 readable primary source(s) discovered from approved publisher discovery.')
        with self.assertRaisesRegex(RuntimeError, 'No unique topic'):
            publisher_guard.generate_unique_article(
                generate, 'morning', None, [], max_candidates=2)

    def test_morning_research_does_not_revert_to_recycled_generic_sitemaps(self):
        from datetime import datetime, timezone
        import tempfile
        from pathlib import Path
        urls = agent.sap_feature_topic_candidates(0)
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(agent, 'REPORT', Path(directory)):
                with mock.patch.dict('os.environ', {'BLOGGER_RESEARCH_VARIANT': '0'}):
                    with mock.patch.object(agent, 'sitemap_candidates', side_effect=AssertionError('sitemap called')):
                        with mock.patch.object(agent, 'feed_candidates', side_effect=AssertionError('feed called')):
                            with mock.patch.object(agent, 'sap_seed_candidates', side_effect=AssertionError('seed called')):
                                with mock.patch.object(agent, 'source_page', side_effect=[
                                    ('<time>2026</time>', 'Source article one ' * 30),
                                    ('<time>2026</time>', 'Source article two ' * 30),
                                ]) as sources:
                                    got, freshness = agent.public_research(
                                        'morning', datetime(2026, 11, 24, tzinfo=timezone.utc))
        self.assertEqual(list(got), urls)
        self.assertEqual(sources.call_count, 2)

    def test_unique_feature_can_be_selected_after_three_duplicate_candidates(self):
        history = [{'title': 'Existing Topic'}]
        generated = iter(['Existing Topic', 'Existing Topic',
                          'Existing Topic', 'Novel Release Center Feature'])
        def generate(slot, now, recent):
            return {'title': next(generated)}, {'quality': 95}
        article, review = publisher_guard.generate_unique_article(
            generate, 'morning', None, history, max_candidates=5)
        self.assertEqual(article['title'], 'Novel Release Center Feature')
        self.assertEqual(review['quality'], 95)

    def test_duplicate_retry_rotates_research_sources_and_restores_environment(self):
        import os
        history = [{'title': 'SAP SuccessFactors Joule Assistant Operational Guide'}]
        observed = []
        def generate(slot, now, recent):
            variant = os.environ.get('BLOGGER_RESEARCH_VARIANT')
            observed.append(variant)
            title = ('SAP SuccessFactors Joule Assistant Operational Guide' if variant == '0'
                     else 'SAP SuccessFactors Time Tracking California Meal Break Sample')
            return {'title': title}, {'quality': 95}
        with mock.patch.dict(os.environ, {'BLOGGER_RESEARCH_VARIANT': 'persist'}):
            article, review = publisher_guard.generate_unique_article(
                generate, 'morning', None, history)
            self.assertEqual(os.environ['BLOGGER_RESEARCH_VARIANT'], 'persist')
        self.assertEqual(observed, ['0', '1'])
        self.assertIn('California', article['title'])

    def test_rejected_duplicate_rewrites_to_new_distinct_topic(self):
        history = [{'title': 'SuccessFactors Onboarding Rehire Configuration'}]
        generated = iter([
            'SuccessFactors Onboarding Rehire Configuration',
            'SuccessFactors RBP Permission Audit Checklist',
        ])
        observed_history = []
        def generate(slot, now, recent):
            observed_history.append(recent)
            return {'title': next(generated)}, {'quality': 95}
        article, review = publisher_guard.generate_unique_article(
            generate, 'morning', None, history)
        self.assertEqual(article['title'], 'SuccessFactors RBP Permission Audit Checklist')
        self.assertEqual(review['quality'], 95)
        self.assertEqual(len(observed_history), 2)
        self.assertEqual(observed_history[1][0]['title'],
                         'SuccessFactors Onboarding Rehire Configuration')

    def test_duplicate_retries_fail_closed_without_publishing(self):
        history = [{'title': 'SuccessFactors Onboarding Rehire Configuration'}]
        calls = []
        def generate(slot, now, recent):
            calls.append(1)
            return {'title': 'SuccessFactors Onboarding Rehire Configuration'}, {'quality': 95}
        with self.assertRaisesRegex(RuntimeError, 'No unique topic'):
            publisher_guard.generate_unique_article(
                generate, 'morning', None, history, max_candidates=3)
        self.assertEqual(len(calls), 3)

    def test_rejects_same_topic_with_reworded_title(self):
        recent = [{'title': 'The Rise of Autonomous HCM: How AI Agents Are Reshaping HR'}]
        self.assertTrue(publisher_guard.is_duplicate_title(
            'Unlocking Autonomous HCM: The Shift to AI-Driven Workforce Management', recent))

    def test_rejects_exact_recent_title(self):
        recent = [{'title': 'Google DeepMind Launches Gemini 3.8 Live for Enterprise'}]
        self.assertTrue(publisher_guard.is_duplicate_title(
            'Google DeepMind Launches Gemini 3.8 Live for Enterprise', recent))

    def test_rejects_gemini_event_with_reworded_announcement_verb(self):
        recent = [{'title': 'Google DeepMind Launches Gemini 3.8 Live with Live Avatar for Enterprise'}]
        self.assertTrue(publisher_guard.is_duplicate_title(
            'Google DeepMind Unveils Gemini 3.8 Live with Live Avatar Capabilities', recent))

    def test_allows_reused_evergreen_source_for_distinct_topic(self):
        recent = [{
            'title': 'SAP SuccessFactors RBP Troubleshooting Guide',
            'content': '<p><a href="https://www.sap.com/news/example-event">Source</a></p>'
        }]
        article = {
            'title': 'SuccessFactors Onboarding 2.0 Rehire Configuration Checklist',
            'paragraphs': [{'source_urls': ['https://www.sap.com/news/example-event']}]
        }
        self.assertFalse(publisher_guard.is_duplicate_article(article, recent))

    def test_allows_distinct_successfactors_topic(self):
        recent = [{'title': 'SAP SuccessFactors RBP Troubleshooting Guide'}]
        self.assertFalse(publisher_guard.is_duplicate_title(
            'SuccessFactors Onboarding 2.0 Rehire Configuration Checklist', recent))

    def test_distinct_enterprise_ai_products_are_not_duplicate(self):
        recent = [{'title': 'SAP Enterprise AI Gateway: What TechEd Announced and What Architects Must Verify'}]
        self.assertFalse(publisher_guard.is_duplicate_title(
            'SAP Business Data Cloud Adds Iceberg, Polaris and Dremio: What Changes for Enterprise AI',
            recent))

    def test_distinct_sap_hcm_features_are_not_duplicate(self):
        recent = [{'title': 'Orchestrating Efficiency: Integrating Onboarding and Operations Assistants in 2H 2026 SuccessFactors'}]
        self.assertFalse(publisher_guard.is_duplicate_title(
            'One Manager Change, Two Updates: SAP SuccessFactors Position Reclassification in 2H 2026',
            recent))

    def test_distinct_genie_and_gemini_models_not_duplicate(self):
        recent = [{'title': 'Google DeepMind Launches Gemini 3.8 Live with Real-Time Avatar Integration'}]
        self.assertFalse(publisher_guard.is_duplicate_title(
            'Google Genie 4: Real-Time AI Worlds With Audio, Access Limits and Business Uses', recent))

    def test_same_genie_model_reworded_still_duplicate(self):
        recent = [{'title': 'Google Genie 4 Real-Time AI Worlds With Audio'}]
        self.assertTrue(publisher_guard.is_duplicate_title(
            'Genie 4: Google Real-Time AI Worlds With Audio and Interactive Features', recent))

    def test_ai_mode_ads_not_claude_enterprise_reports(self):
        recent = [{'title': 'Claude Enterprise Adds Smart Reports, Surveys and Pooled Budgets: What AI Leaders Can Actually Measure'}]
        self.assertFalse(publisher_guard.is_duplicate_title(
            'Google AI Mode Ads Expand to 10 Countries: What Marketers Can Actually Control', recent))

    def test_distinct_aws_products_with_shared_migration_terms_are_not_duplicate(self):
        recent = [{'title': 'Amazon DevOps Guru Closes to New Customers Today: The 2027 Shutdown Migration Checklist'}]
        self.assertFalse(publisher_guard.is_duplicate_title(
            'AWS Agent Registry Old Namespace Shuts Down October 30: Migration Checklist for AI Agents', recent))

    def test_same_aws_agent_registry_topic_reworded_is_duplicate(self):
        recent = [{'title': 'AWS Agent Registry Old Namespace Shuts Down October 30: Migration Checklist for AI Agents'}]
        self.assertTrue(publisher_guard.is_duplicate_title(
            'AWS Agent Registry Namespace Shutdown October 30: AI Agent Migration Checklist', recent))

    def test_same_aws_devops_guru_topic_reworded_is_duplicate(self):
        recent = [{'title': 'Amazon DevOps Guru Closes to New Customers Today: The 2027 Shutdown Migration Checklist'}]
        self.assertTrue(publisher_guard.is_duplicate_title(
            'Amazon DevOps Guru Shutdown: 2027 Migration Checklist for Existing Customers', recent))

    def test_distinct_successfactors_articles_sharing_november_13_are_not_duplicates(self):
        recent = [{'title': 'SAP SuccessFactors Proxy Rights: Automatic All-Module Access on November 13'}]
        candidate = 'SAP SuccessFactors Onboarding Adds Three Event Hub Signals: What to Test Before November 13'
        self.assertIsNone(publisher_guard.duplicate_title_match(candidate, recent))

    def test_same_onboarding_event_hub_topic_remains_duplicate(self):
        recent = [{'title': 'SAP SuccessFactors Onboarding Adds Three Event Hub Signals: What to Test Before November 13'}]
        candidate = 'SAP SuccessFactors Onboarding Event Hub Signals: Three Changes for November 13'
        self.assertTrue(publisher_guard.is_duplicate_title(candidate, recent))

    def test_shared_date_only_is_not_duplicate_but_shared_topic_is(self):
        self.assertFalse(publisher_guard.is_duplicate_title('New Payroll Interface November 13',
            [{'title': 'Onboarding Event Hub November 13'}]))
        self.assertTrue(publisher_guard.is_duplicate_title('Onboarding Event Hub November 13',
            [{'title': 'Onboarding Event Hub November 13'}]))

    def test_distinct_nemoclaw_and_onboarding_articles_are_not_duplicates(self):
        recent = [{'title': 'SAP SuccessFactors Onboarding Adds Three Event Hub Signals: What to Test Before November 13'}]
        candidate = 'NVIDIA NemoClaw Now Supports Three Agent Harnesses: What to Test Before Production'
        self.assertIsNone(publisher_guard.duplicate_title_match(candidate, recent))

    def test_same_nemoclaw_topic_reworded_still_duplicate(self):
        recent = [{'title': 'NVIDIA NemoClaw Now Supports Three Agent Harnesses: What to Test Before Production'}]
        candidate = 'NVIDIA NemoClaw Supports Three Agent Harnesses: Enterprise Production Tests'
        self.assertTrue(publisher_guard.is_duplicate_title(candidate, recent))

    def test_veracode_security_and_copilot_harness_are_not_duplicates(self):
        recent = [{'title': 'Microsoft Copilot Harness in Foundry: Public Preview, Pricing and Five Enterprise Tests'}]
        candidate = 'AI Code Security Reaches 62%, but Java Stays at 31%: Five Enterprise Tests'
        self.assertIsNone(publisher_guard.duplicate_title_match(candidate, recent))

    def test_veracode_security_same_topic_reworded_still_duplicate(self):
        recent = [{'title': 'AI Code Security Reaches 62%, but Java Stays at 31%: Five Enterprise Tests'}]
        candidate = 'AI Code Security 62 Percent: Java at 31 Percent and Five Tests'
        self.assertTrue(publisher_guard.is_duplicate_title(candidate, recent))

    def test_sap_max_plan_and_docusign_are_distinct_topics(self):
        recent = [{'title': 'Docusign Agreement Management Now Available for SAP SuccessFactors: Offer Letters and Onboarding'}]
        candidate = 'SAP Max Success Plan Now Available Through Cloud Choice and Resell Partners: What Changes'
        self.assertIsNone(publisher_guard.duplicate_title_match(candidate, recent))

    def test_same_sap_max_success_plan_partner_rollout_still_duplicate(self):
        recent = [{'title': 'SAP Max Success Plan Now Available Through Cloud Choice and Resell Partners: What Changes'}]
        candidate = 'Max Success Plan Available via SAP Cloud Choice and Resell Partners'
        self.assertTrue(publisher_guard.is_duplicate_title(candidate, recent))

    def test_sap_cohere_north_not_duplicate_of_meta_teen_safety(self):
        # Regression: common editorial wording "need to know" is not topic identity.
        recent = [{
            'title': 'Meta AI Teen Safety Alerts Expand to Facebook and Messenger: What Parents Need to Know'
        }]
        candidate = 'SAP Cohere North Is Generally Available: What Enterprise Architects Need to Know About Sovereign AI Agents'
        self.assertIsNone(publisher_guard.duplicate_title_match(candidate, recent))

    def test_sap_cohere_north_not_duplicate_of_github_ga(self):
        # "Generally available" is release boilerplate, not product identity.
        recent = [{
            'title': 'GitHub Agentic Workflows Are Generally Available: Automate CI, Reviews and Repository Maintenance Safely'
        }]
        candidate = 'SAP Cohere North Is Generally Available: What Enterprise Architects Need to Know About Sovereign AI Agents'
        self.assertIsNone(publisher_guard.duplicate_title_match(candidate, recent))

    def test_sap_cohere_north_not_duplicate_of_agent_memory_ga(self):
        recent = [{
            'title': 'SAP Agent Memory Service Is Generally Available: How to Build AI Agents That Remember Without Exposing HR Data'
        }]
        candidate = 'SAP Cohere North Is Generally Available: What Enterprise Architects Need to Know About Sovereign AI Agents'
        self.assertIsNone(publisher_guard.duplicate_title_match(candidate, recent))

    def test_same_cohere_north_topic_remains_duplicate(self):
        recent = [{
            'title': 'SAP Cohere North Is Generally Available: What Enterprise Architects Need to Know About Sovereign AI Agents'
        }]
        candidate = 'Cohere North Now Generally Available on SAP Business AI Platform: Sovereign AI Agents'
        self.assertTrue(publisher_guard.is_duplicate_title(candidate, recent))

    def test_evening_preserves_independent_global_ai_discovery(self):
        original = list(agent.DOMAINS['evening'])
        self.assertIn('openai.com', original)
        self.assertIn('anthropic.com', original)
        self.assertIn('aws.amazon.com', original)
        with mock.patch.object(agent.Blogger, 'posts'), mock.patch.object(agent, 'make_article'):
            publisher_guard.install()
            self.assertEqual(agent.DOMAINS['evening'], original)
            self.assertTrue(agent.allowed_url('https://openai.com/index/example/', 'evening'))
            self.assertTrue(agent.allowed_url('https://aws.amazon.com/blogs/machine-learning/example/', 'evening'))
            self.assertFalse(agent.allowed_url('https://untrusted.example/article', 'evening'))


if __name__ == '__main__':
    unittest.main()


class TopicExhaustionExitTests(unittest.TestCase):
    def test_exhaustion_exits_3_so_workflow_does_not_retry(self):
        publisher_guard.TOPIC_EXHAUSTED['hit'] = False
        def generate(slot, now, recent):
            raise RuntimeError('Fewer than 2 readable primary source(s) discovered from approved publisher discovery.')
        with self.assertRaisesRegex(RuntimeError, 'No unique topic'):
            publisher_guard.generate_unique_article(generate, 'morning', None, [], max_candidates=2)
        self.assertTrue(publisher_guard.TOPIC_EXHAUSTED['hit'])
        with mock.patch.object(publisher_guard, 'install'), \
                mock.patch.object(publisher_guard.agent, 'main',
                                  side_effect=RuntimeError('Slots failed: evening')):
            with self.assertRaises(SystemExit) as ctx:
                publisher_guard.main()
        self.assertEqual(ctx.exception.code, publisher_guard.EXIT_TOPIC_EXHAUSTED)
        publisher_guard.TOPIC_EXHAUSTED['hit'] = False


class ExhaustionDiagnosticsTests(unittest.TestCase):
    def test_failed_review_gates_names_each_failing_gate(self):
        err = ('Editorial gate rejected after bounded revision: '
               '{"quality": 85, "seo": 90, "geo": 90, "evidence": "HIGH", '
               '"supported": true, "duplicate": false, "topical": true, "fresh": false}')
        self.assertEqual(publisher_guard._failed_review_gates(err), ['quality', 'fresh'])

    def test_failed_review_gates_tolerates_unparseable_error(self):
        self.assertEqual(publisher_guard._failed_review_gates('no json here'), [])

    def test_breakdown_lists_outcomes(self):
        text = publisher_guard._exhaustion_breakdown([
            {'variant': 0, 'outcome': 'REJECTED_DUPLICATE'},
            {'variant': 1, 'outcome': 'REJECTED_INDEPENDENT_EDITORIAL',
             'failed_gates': ['fresh']}])
        self.assertIn('v0=REJECTED_DUPLICATE', text)
        self.assertIn('v1=REJECTED_INDEPENDENT_EDITORIAL(fresh)', text)

    def test_morning_review_prompt_has_no_two_day_window(self):
        with open('agent.py') as fh:
            src = fh.read()
        self.assertIn('no 2-day', src)

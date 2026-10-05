import unittest
import publisher_guard


class PublisherGuardTests(unittest.TestCase):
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

    def test_evening_sources_are_sap_only(self):
        self.assertEqual(publisher_guard.EVENING_DOMAINS, ['sap.com'])


if __name__ == '__main__':
    unittest.main()

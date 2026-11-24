"""Regression gates for reviewed, same-day SAP SuccessFactors catch-up."""
import unittest
from unittest import mock
import publish_approved_catalog as catalog
import publish_approved_oracle as guarded

SLUG = "sap-techwolf-successfactors-architect-readiness-checks-20261124"
TITLE = "SAP Completes TechWolf Acquisition: Five Checks for SuccessFactors Architects"


class ReviewedCatchupTests(unittest.TestCase):
    def test_exact_new_article_is_approved_with_two_sources(self):
        path, title, label, hosts = catalog.load_article(SLUG)
        self.assertTrue(path.is_file())
        self.assertEqual(title, TITLE)
        self.assertEqual(label, "approved-" + SLUG)
        self.assertEqual(hosts, {"news.sap.com"})
        content = path.read_text()
        self.assertIn("not confirmed", content)
        self.assertNotIn("guarantees", content.lower())
        with mock.patch.object(guarded, "ARTICLE_PATH", path):
            with mock.patch.object(guarded, "TITLE", title):
                with mock.patch.object(guarded, "SOURCE_HOSTS", hosts):
                    guarded.validate_content(content)

    def test_current_day_requires_signed_off_independent_evidence(self):
        with mock.patch.object(catalog, "_today_amsterdam", return_value="2026-11-24"):
            labels, category = catalog.approved_slot_metadata(SLUG)
        self.assertEqual(labels, ["v2-2026-11-24-morning"])
        self.assertEqual(category, "SAP SuccessFactors")

    def test_wrong_date_refuses_to_relabel_old_content_as_new(self):
        with mock.patch.object(catalog, "_today_amsterdam", return_value="2026-11-25"):
            with self.assertRaisesRegex(RuntimeError, "current Amsterdam date"):
                catalog.approved_slot_metadata(SLUG)

    def test_legacy_approved_catalog_preserves_existing_behavior(self):
        labels, category = catalog.approved_slot_metadata(
            "joule-successfactors-identity-propagation-2026-10-28")
        self.assertEqual((labels, category), ([], "AI News"))


if __name__ == "__main__":
    unittest.main()

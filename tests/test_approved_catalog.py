"""Offline checks for approved article catalog and fail-closed input parsing."""
import unittest
from pathlib import Path

from publish_approved_catalog import load_article


class ApprovedCatalogTests(unittest.TestCase):
    def test_known_approved_article(self):
        path, title, label, hosts = load_article(
            "joule-successfactors-identity-propagation-2026-10-28"
        )
        self.assertTrue(path.is_file())
        self.assertTrue(title.startswith("Joule to SAP SuccessFactors"))
        self.assertEqual(label, "approved-" + path.stem)
        self.assertIn("community.sap.com", hosts)

    def test_rejects_unapproved_slug(self):
        with self.assertRaises(RuntimeError):
            load_article("unknown-article")

    def test_rejects_path_traversal(self):
        for slug in ("../secrets", "/tmp/file", "a_b", "a;echo bad"):
            with self.subTest(slug=slug), self.assertRaises(RuntimeError):
                load_article(slug)


if __name__ == "__main__":
    unittest.main()

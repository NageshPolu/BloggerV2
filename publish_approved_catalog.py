"""Publish a specifically approved article through the existing guarded Blogger route.

A GitHub Actions push signal supplies only the slug. Article HTML and the
allow-listed metadata are read exclusively from the main-branch checkout.
No prompt text, article body, URL, or shell command is accepted from the signal.
"""
import json
import re
import sys
from pathlib import Path

import publish_approved_oracle as guarded

CATALOG = Path("approved_articles/approved_catalog.json")
ARTICLES = Path("approved_articles")


def load_article(slug):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or len(slug) > 100:
        raise RuntimeError("Invalid approved article slug.")
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    if not isinstance(catalog, dict) or slug not in catalog:
        raise RuntimeError("Article is not in the approved main-branch catalog.")
    item = catalog[slug]
    if item.get("review_status") != "approved_source_checked":
        raise RuntimeError("Article is not approved for publishing.")
    if not isinstance(item.get("quality_score"), (int, float)) or item["quality_score"] < 8:
        raise RuntimeError("Article did not meet the editorial quality gate.")
    title = item.get("title")
    if not isinstance(title, str) or not 20 <= len(title) <= 180:
        raise RuntimeError("Approved title missing or invalid.")
    label = item.get("label")
    if label != "approved-" + slug:
        raise RuntimeError("Approved label must match exact article slug.")
    hosts = item.get("source_hosts")
    if not isinstance(hosts, list) or not hosts or any(
        not isinstance(h, str) or not re.fullmatch(r"[a-z0-9.-]+", h) for h in hosts
    ):
        raise RuntimeError("Approved source host allow-list invalid.")
    article_path = ARTICLES / (slug + ".html")
    if not article_path.is_file():
        raise RuntimeError("Approved HTML file missing from main branch.")
    return article_path, title, label, set(hosts)


def _today_amsterdam():
    import datetime
    import agent
    return datetime.datetime.now(agent.AMSTERDAM).date().isoformat()


def approved_slot_metadata(slug):
    """Optional manually reviewed same-day catch-up, not a general bypass."""
    item = json.loads(CATALOG.read_text(encoding="utf-8"))[slug]
    label = item.get("slot_label")
    if label is None:
        return [], "AI News"
    match = re.fullmatch(r"v2-(20[0-9]{2}-[0-9]{2}-[0-9]{2})-(morning|evening)", label)
    if not match or item.get("category") != "SAP SuccessFactors" or match.group(2) != "morning":
        raise RuntimeError("Unsupported or invalid approved daily-slot metadata.")
    # Prevent future-dated, misdated or historical relabeling as today's work.
    if match.group(1) != _today_amsterdam():
        raise RuntimeError("Approved catch-up label does not match current Amsterdam date.")
    evidence_file = ARTICLES / (slug + ".review.json")
    if not evidence_file.is_file():
        raise RuntimeError("Independent editorial source-review evidence missing.")
    evidence = json.loads(evidence_file.read_text(encoding="utf-8"))
    sources = set(evidence.get("primary_sources") or [])
    if len(sources) < 2 or not all(u.startswith("https://news.sap.com/") for u in sources):
        raise RuntimeError("Insufficient verified SAP primary evidence.")
    if (evidence.get("reviewed_on") != match.group(1)
            or evidence.get("editorial_controls", {}).get("independent_review_model")
            == evidence.get("editorial_controls", {}).get("draft_model")):
        raise RuntimeError("Independent source-review evidence invalid.")
    if (not evidence.get("draft_claims_removed")
            or evidence.get("quality_score", 0) < 8
            or evidence.get("quality_score", 0) != item.get("quality_score")):
        raise RuntimeError("Review rejection notes or approved score missing.")
    return [label], item["category"]


def main():
    if len(sys.argv) != 2:
        raise RuntimeError("Exactly one approved article slug required.")
    path, title, label, hosts = load_article(sys.argv[1])
    slot_labels, category = approved_slot_metadata(sys.argv[1])
    guarded.ARTICLE_PATH = path
    guarded.TITLE = title
    guarded.LABEL = label
    guarded.SOURCE_HOSTS = hosts
    guarded.EXTRA_LABELS = slot_labels
    guarded.POST_CATEGORY = category
    guarded.main()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("APPROVED CATALOG PUBLISH FAILED: " + str(exc), file=sys.stderr)
        sys.exit(1)

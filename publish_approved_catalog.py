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


def main():
    if len(sys.argv) != 2:
        raise RuntimeError("Exactly one approved article slug required.")
    path, title, label, hosts = load_article(sys.argv[1])
    guarded.ARTICLE_PATH = path
    guarded.TITLE = title
    guarded.LABEL = label
    guarded.SOURCE_HOSTS = hosts
    guarded.main()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("APPROVED CATALOG PUBLISH FAILED: " + str(exc), file=sys.stderr)
        sys.exit(1)

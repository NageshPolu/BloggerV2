"""Supplemental publication of recently reviewed main-branch catalog articles.

This never generates or approves article text. It selects one still-fresh,
source-reviewed article; the exact approved-catalog publisher remains the only
writer and independently verifies the resulting public Blogger page.
The two original daily slots are never changed or consumed by this job.
"""
import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import agent
import publisher_guard
from publish_approved_catalog import CATALOG, load_article

AMSTERDAM = ZoneInfo("Europe/Amsterdam")
REPORT = Path("reports/supplemental-catalog.json")
LOCAL_HOURS = {10, 13, 20}
MAX_DAILY_SUPPLEMENTS = 3
MAX_SOURCE_AGE_DAYS = 5
MIN_QUALITY = 8.5
# Commercial relevance is a prioritization hypothesis, not a measured CPM.
COMMERCIAL_TERMS = (
    "security", "governance", "compliance", "risk", "migration", "cost",
    "pricing", "cloud", "enterprise", "integration", "api", "automation",
    "identity", "architecture", "licensing", "finance", "agent",
)


def local_date(timestamp):
    try:
        return datetime.fromisoformat(str(timestamp).replace("Z", "+00:00")).astimezone(
            AMSTERDAM
        ).date()
    except (TypeError, ValueError):
        return None


def todays_supplements(history, now):
    today = now.astimezone(AMSTERDAM).date()
    return sum(
        1 for p in history
        if local_date(p.get("published")) == today
        and any(str(label).startswith("approved-") for label in (p.get("labels") or []))
    )


def ranked_candidates(catalog, history, now):
    """Use main-branch approved metadata plus real Blogger history; fail closed."""
    today = now.astimezone(AMSTERDAM).date()
    result = []
    for slug, item in catalog.items():
        if not isinstance(item, dict):
            continue
        if item.get("review_status") != "approved_source_checked":
            continue
        score = item.get("quality_score")
        if isinstance(score, bool) or not isinstance(score, (int, float)) or score < MIN_QUALITY:
            continue
        try:
            source_date = datetime.strptime(item.get("source_date", ""), "%Y-%m-%d").date()
        except (TypeError, ValueError):
            continue
        age = (today - source_date).days
        if not 0 <= age <= MAX_SOURCE_AGE_DAYS:
            continue
        title = item.get("title", "")
        if not title or publisher_guard.duplicate_title_match(title, history):
            continue
        # Existing publication labels are an additional hard uniqueness gate.
        if any(item.get("label") in (p.get("labels") or []) for p in history):
            continue
        try:
            load_article(slug)
        except (ValueError, RuntimeError, OSError, KeyError):
            continue
        commercial = sum(term in title.casefold() for term in COMMERCIAL_TERMS)
        priority = (float(score), -age, min(commercial, 3))
        result.append((priority, slug, item))
    return sorted(result, key=lambda item: (item[0], item[1]), reverse=True)


def record(status, **details):
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    value = {"status": status, "checkedAt": datetime.now(timezone.utc).isoformat(),
             **details}
    REPORT.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    print("Supplemental catalog:", json.dumps(value))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    hour = now.astimezone(AMSTERDAM).hour
    if hour not in LOCAL_HOURS and not args.dry_run:
        record("NOT_DUE", localHour=hour)
        return
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    if not isinstance(catalog, dict):
        raise RuntimeError("Main-branch approved catalog is not an object.")
    blog = agent.Blogger()
    info = blog.call()
    if info.get("url", "").removesuffix("/").split("//")[-1] != "www.nageshpolu.com":
        if info.get("url", "").removesuffix("/").split("//")[-1] != "nageshpolu.com":
            raise RuntimeError("Unexpected Blogger destination; no write attempted.")
    history = blog.posts(history=True)
    today_count = todays_supplements(history, now)
    if today_count >= MAX_DAILY_SUPPLEMENTS:
        record("DAILY_CAP_REACHED", publishedToday=today_count, cap=MAX_DAILY_SUPPLEMENTS)
        return
    candidates = ranked_candidates(catalog, history, now)
    if not candidates:
        record("NO_ELIGIBLE_APPROVED_ARTICLE", publishedToday=today_count,
               policy="Fresh source-reviewed catalog only; no fabricated publication.")
        return
    _, slug, item = candidates[0]
    if args.dry_run:
        record("DRY_RUN", slug=slug, title=item["title"],
               eligibleCount=len(candidates), publishedToday=today_count)
        return
    # The verified exact-article publisher, not this selector, performs all writes.
    record("SELECTED_FOR_GUARDED_PUBLICATION", slug=slug,
           title=item["title"], eligibleCount=len(candidates))
    subprocess.run([sys.executable, "publish_approved_catalog.py", slug], check=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        record("FAILED", error=str(exc))
        sys.exit(1)

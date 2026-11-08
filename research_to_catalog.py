"""Source-grounded article intake into the existing exact-article catalog.

Writes only new reviewed HTML and catalog metadata on the Actions worktree.
The workflow creates a PR; the existing exact-article publisher is the only
Blogger write pathway. No generator output can directly trigger publication.
"""
import argparse
import html
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import agent
import publisher_guard
from publish_approved_catalog import CATALOG, ARTICLES

REPORT = Path("reports/catalog-intake.json")
SOURCE_AGE_LIMIT_DAYS = 5


class NoEligibleCandidate(RuntimeError):
    """Healthy intake completed without a candidate that passed every gate."""


def is_candidate_rejection(exc):
    """Distinguish normal editorial/source rejection from operational failure."""
    message = str(exc)
    prefixes = (
        "Independent editorial gate not passed.",
        "Event date outside bounded recent-news window.",
        "Title missing or invalid.",
        "Already covered in Blogger or approved catalog:",
        "Exact approved slug already exists.",
        "Independent catalog intake requires two distinct verified primary URLs.",
        "Invalid primary source URL or host.",
        "Generated approved article HTML failed safety or length requirements.",
        "Article did not retain at least five source citations.",
        "Editorial gate rejected after bounded revision",
        "Duplicate title rejected.",
        "No unique topic passed deterministic duplicate screening",
        "AI announcement date is stale or in the future.",
        "Article evidence coverage failed:",
        "Article length failed after repair:",
        "Editorial revision failed source coverage gate.",
        "Editorial revision failed announcement freshness gate.",
        "Fewer than ",
        "Missing article title.",
        "Invalid article structure.",
        "Invalid article paragraph.",
        "Article contains missing or unverified citations.",
    )
    return message.startswith(prefixes)


def approved_slug(title, event_date):
    words = re.findall(r"[a-z0-9]+", title.lower())
    slug = "-".join(words)[:74].strip("-")
    suffix = event_date.replace("-", "")
    if not slug or not re.fullmatch(r"20[0-9]{6}", suffix):
        raise RuntimeError("Invalid generated article slug or event date.")
    return slug + "-" + suffix


def prepare(article, review, now, catalog, history):
    if not agent.review_passes(review):
        raise RuntimeError("Independent editorial gate not passed.")
    if not isinstance(article, dict):
        raise RuntimeError("Article JSON missing.")
    try:
        event_date = datetime.strptime(article["event_date"], "%Y-%m-%d").date()
    except (KeyError, TypeError, ValueError):
        raise RuntimeError("Date must be a verified YYYY-MM-DD event date.") from None
    source_age = (now.date() - event_date).days
    if not 0 <= source_age <= SOURCE_AGE_LIMIT_DAYS:
        raise RuntimeError("Event date outside bounded recent-news window.")
    title = str(article.get("title", "")).strip()
    if not 20 <= len(title) <= 180:
        raise RuntimeError("Title missing or invalid.")
    existing_titles = [
        {"title": item.get("title", "")} for item in catalog.values()
        if isinstance(item, dict)
    ]
    conflict = (publisher_guard.duplicate_title_match(title, existing_titles)
                or publisher_guard.duplicate_title_match(title, history))
    if conflict:
        raise RuntimeError("Already covered in Blogger or approved catalog: " + conflict["title"])
    slug = approved_slug(title, article["event_date"])
    if slug in catalog or (ARTICLES / (slug + ".html")).exists():
        raise RuntimeError("Exact approved slug already exists.")
    cited = set()
    for paragraph in article.get("paragraphs", []):
        cited.update(paragraph.get("source_urls") or [])
    if len(cited) < 2:
        raise RuntimeError("Independent catalog intake requires two distinct verified primary URLs.")
    hosts = sorted({urlparse(url).hostname for url in cited})
    if not hosts or any(not host or not re.fullmatch(r"[a-z0-9.-]+", host)
                        or urlparse(url).scheme != "https" for url in cited for host in [urlparse(url).hostname]):
        raise RuntimeError("Invalid primary source URL or host.")
    body = "<h1>" + html.escape(title) + "</h1>\n" + agent.render(article)
    if len(body) < 4000 or body.lower().count("<script") or body.lower().count("<iframe"):
        raise RuntimeError("Generated approved article HTML failed safety or length requirements.")
    if len(re.findall(r'href=["\']https://', body)) < 5:
        raise RuntimeError("Article did not retain at least five source citations.")
    metadata = {
        "title": title,
        "label": "approved-" + slug,
        "source_hosts": hosts,
        "source_date": article["event_date"],
        "review_status": "approved_source_checked",
        "quality_score": round(review["quality"] / 10, 1),
    }
    return slug, metadata, body


def candidate_slots(requested, now):
    """Return one explicit stream or both streams for auto, preferred first."""
    if requested in ("morning", "evening"):
        return [requested]
    local_hour = now.astimezone(agent.AMSTERDAM).hour
    preferred = "morning" if local_hour % 2 == 0 else "evening"
    return [preferred, "evening" if preferred == "morning" else "morning"]


def select_candidate(requested, now, catalog, history):
    """Try one bounded reselection per stream, then the alternate stream for auto."""
    editorial_history = [
        {"title": item["title"]}
        for item in catalog.values()
        if isinstance(item, dict) and isinstance(item.get("title"), str)
    ] + history
    failures = []
    slots = candidate_slots(requested, now)
    for slot in slots:
        slot_history = list(editorial_history)
        for attempt in range(2):
            article = None
            try:
                article, review = publisher_guard.generate_unique_article(
                    agent.make_article, slot, now, slot_history, max_candidates=3
                )
                slug, metadata, body = prepare(article, review, now, catalog, history)
                return slot, slug, metadata, body, article, review, failures
            except RuntimeError as exc:
                if not is_candidate_rejection(exc):
                    raise
                failures.append({"slot": slot, "attempt": attempt + 1,
                                 "reason": str(exc)})
                # If generation succeeded but deterministic intake validation rejected
                # the candidate, exclude that topic once and ask for a different one.
                # Provider/editorial failures that return no article move to the next
                # stream rather than blindly repeating the same failing request.
                if article and isinstance(article.get("title"), str) and attempt == 0:
                    slot_history = [{"title": article["title"]}] + slot_history
                    continue
                break
    if len(slots) == 1:
        raise NoEligibleCandidate(failures[-1]["reason"])
    raise NoEligibleCandidate("No eligible candidate across reviewed streams: " +
                              json.dumps(failures, ensure_ascii=False))


def radar_reporting(status, info):
    """Observability only. Never authorizes publication or changes review gates."""
    failures = info.get("priorFailures", [])
    if not isinstance(failures, list):
        failures = []
    counts = {"duplicate": 0, "outdated": 0, "source": 0, "quality": 0, "other": 0}
    evidence = []
    for failure in failures:
        reason = str(failure.get("reason", ""))
        lower = reason.lower()
        category = ("duplicate" if "duplicate" in lower or "already covered" in lower
                    else "outdated" if "stale" in lower or "date outside" in lower
                    else "source" if "source" in lower or "citation" in lower
                    else "quality" if "editorial" in lower or "quality" in lower
                    else "other")
        counts[category] += 1
        evidence.append({**failure, "category": category})
    approved = int(status == "REVIEWED_PR_CANDIDATE")
    slot = info.get("requestedSlot", "unknown")
    return {
        "schemaVersion": 1,
        "stream": {"morning": "sap-successfactors", "evening": "global-ai",
                   "auto": "mixed"}.get(slot, "unknown"),
        "sapWideCoverage": "not_independently_measured",
        "discoveredNewsCount": None,
        "approvedForStaging": approved,
        "rejectedAttempts": len(evidence),
        "rejectionCategories": counts,
        "rejectionEvidence": evidence,
        "verifiedPublications": 0,
        "publicationState": "intake_does_not_publish",
        "measurementLimit": "Discovery totals and live publications require separate evidence.",
    }


def write_report(status, **info):
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    payload = {"status": status, "recordedAt": datetime.now(timezone.utc).isoformat(), **info}
    payload["radarReporting"] = radar_reporting(status, payload)\n    REPORT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print("Catalog intake:", json.dumps(payload))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--slot", choices=["auto", "morning", "evening"], required=True)
    args = parser.parse_args()
    if not os.getenv("GROQ_API_KEY"):
        raise RuntimeError("Free Groq drafting/review is not configured; no stage created.")
    required = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET",
                "BLOGGER_REFRESH_TOKEN", "BLOGGER_BLOG_ID")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise RuntimeError("Blogger read-only history unavailable: " + ", ".join(missing))
    now = datetime.now(timezone.utc)
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    if not isinstance(catalog, dict):
        raise RuntimeError("Approved catalog must remain an object.")
    blog = agent.Blogger()
    site = urlparse(blog.call().get("url", "")).hostname
    if site not in ("www.nageshpolu.com", "nageshpolu.com"):
        raise RuntimeError("Unexpected Blogger site; no article staged.")
    # Live history + the current main-branch catalog prevents revisiting staged topics.
    history = blog.posts(history=True)
    selected_slot, slug, metadata, body, article, review, prior_failures = select_candidate(
        args.slot, now, catalog, history
    )
    # Output is staged in the isolated branch/PR; only main-reviewed content
    # becomes eligible for the separate catalog publisher later.
    ARTICLES.mkdir(exist_ok=True)
    (ARTICLES / (slug + ".html")).write_text(body + "\n", encoding="utf-8")
    catalog[slug] = metadata
    CATALOG.write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_report("REVIEWED_PR_CANDIDATE", slot=selected_slot, slug=slug,
                 title=metadata["title"], review=review, requestedSlot=args.slot, priorFailures=prior_failures,
                 sourceUrls=sorted(set(
                     url for p in article["paragraphs"] for url in p["source_urls"])),
                 bloggerPostCreated=False)


if __name__ == "__main__":
    try:
        main()
    except NoEligibleCandidate as exc:
        # A clean research pass with no article that satisfies every gate is not
        # an infrastructure failure and must never be misreported as one.
        write_report("NO_ELIGIBLE_CANDIDATE", reason=str(exc), bloggerPostCreated=False)
        sys.exit(0)
    except Exception as exc:
        write_report("NOT_STAGED", reason=str(exc), bloggerPostCreated=False)
        sys.exit(1)

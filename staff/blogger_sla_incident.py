"""BloggerV2 unattended SLA escalation; no credentials or article bodies in issues.

The Github Actions watchdog proves Blogger API LIVE status and public HTML.
An issue is opened only if guarded recovery failed, and is closed only after
every due slot's watchdog report shows COMPLETE with exact post identity.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

# Run as `python staff/blogger_sla_incident.py`, sys.path[0] is staff/, so the
# repo-root watchdog module must be made importable explicitly.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

AMSTERDAM = ZoneInfo("Europe/Amsterdam")
REPORT = Path("reports")
PREFIX = "BloggerV2 publication SLA failure: "
API = "https://api.github.com"


def incident_date(now):
    local = now.astimezone(AMSTERDAM)
    # The watchdog checks yesterday until the 07:15 morning deadline.
    if (local.hour, local.minute) < (7, 15):
        return (local.date() - timedelta(days=1)).isoformat()
    return local.date().isoformat()


def due_slot_reports(now):
    import watchdog
    due = watchdog.due_checks(now)
    if not due:
        return [], False
    rows = []
    for slot, date in due:
        path = REPORT / ("watchdog-" + date + "-" + slot + ".json")
        if not path.is_file():
            return due, False
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return due, False
        if (item.get("status") != "COMPLETE" or item.get("slot") != slot
                or item.get("label") != "v2-" + date + "-" + slot
                or not item.get("post_id")
                or not str(item.get("url", "")).startswith("https://www.nageshpolu.com/")):
            return due, False
        rows.append(item)
    return rows, True


def api_request(path, method="GET", payload=None):
    token = os.environ["GH_TOKEN"]
    url = API + path
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
        "User-Agent": "BloggerV2-SLA-Guardian",
    })
    with urllib.request.urlopen(req, timeout=25) as resp:
        raw = resp.read(1000000)
    return json.loads(raw) if raw else {}


def find_issue(repository, title):
    # Exact title matching avoids search indexing delays and duplicate alerts.
    for page in range(1, 6):
        result = api_request("/repos/" + repository + "/issues?state=all&per_page=100&page=" + str(page))
        for item in result:
            if "pull_request" not in item and item.get("title") == title:
                return item
        if len(result) < 100:
            return None
    raise RuntimeError("Issue search pagination exceeded; refusing duplicate.")


def open_incident(now):
    repository = os.environ["GITHUB_REPOSITORY"]
    date = incident_date(now)
    title = PREFIX + date
    issue = find_issue(repository, title)
    if issue and issue.get("state") == "open":
        print("Existing unresolved Blogger incident:", issue["html_url"])
        return
    run_url = ("https://github.com/" + repository + "/actions/runs/" +
               os.environ.get("GITHUB_RUN_ID", ""))
    body = (
        "@NageshPolu\n\n"
        "**Autonomous Blogger recovery failed** for the Europe/Amsterdam publication date "
        + date + ". At least one required post is still missing or verification could not complete.\n\n"
        "**Run:** " + run_url + "\n\n"
        "**Target:** one SAP SuccessFactors morning article and one AI-news evening article, "
        "each with exact slot label, unique Blogger LIVE post ID, canonical URL and public title readback.\n\n"
        "The publisher's source evidence, duplicate checks and independent editorial review "
        "were preserved. Inspect the linked workflow's failed step and evidence artifacts. "
        "No manual reminder was needed to detect this incident. "
        "This incident closes automatically after the independent watchdog confirms all due posts."
    )
    if issue:
        result = api_request("/repos/" + repository + "/issues/" + str(issue["number"]),
                             "PATCH", {"state": "open", "body": body})
    else:
        result = api_request("/repos/" + repository + "/issues", "POST",
                             {"title": title, "body": body})
    print("Opened Blogger SLA incident:", result.get("html_url", ""))


def verify_prior_day(now, date):
    """Verify yesterday's two labels directly when current-day watchdog moved on.

    Never use a publisher success flag as evidence. This applies only to the
    immediately previous local calendar day and uses the independent LIVE/API
    and public exact-title verifier, including its HTTP429 fail-closed handling.
    """
    yesterday = (now.astimezone(AMSTERDAM).date() - timedelta(days=1)).isoformat()
    if date != yesterday:
        raise RuntimeError("Historical incident resolution limited to yesterday.")
    import watchdog
    blog = watchdog.Blogger()
    return [watchdog.verify_slot(blog, slot, now, date)
            for slot in ("morning", "evening")]


def resolve_incident(now):
    repository = os.environ["GITHUB_REPOSITORY"]
    primary = incident_date(now)
    yesterday = (now.astimezone(AMSTERDAM).date() - timedelta(days=1)).isoformat()
    dates = [primary] + ([yesterday] if primary != yesterday else [])
    for date in dates:
        issue = find_issue(repository, PREFIX + date)
        if not issue or issue.get("state") != "open":
            continue
        if date == primary:
            due, verified = due_slot_reports(now)
        else:
            try:
                due = verify_prior_day(now, date)
                verified = True
            except RuntimeError as exc:
                due, verified = [], False
                print("Prior-day issue remains open; independent verification failed:", str(exc))
        if not verified:
            print("Keeping issue open: incomplete exact Blogger LIVE and public verification for", date)
            continue
        evidence = "\n".join("- " + item["slot"] + ": " + item["url"] +
                              " (post " + str(item["post_id"]) + ")" for item in due)
        api_request("/repos/" + repository + "/issues/" + str(issue["number"]) + "/comments",
                    "POST", {"body": "Recovered and independently verified LIVE by BloggerV2 watchdog:\n" + evidence})
        result = api_request("/repos/" + repository + "/issues/" + str(issue["number"]),
                             "PATCH", {"state": "closed"})
        print("Resolved Blogger SLA incident:", result.get("html_url", ""))


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("open", "resolve"):
        raise SystemExit("Usage: python staff/blogger_sla_incident.py open|resolve")
    if not os.getenv("GH_TOKEN") or not os.getenv("GITHUB_REPOSITORY"):
        raise SystemExit("GH_TOKEN and GITHUB_REPOSITORY are required.")
    action = open_incident if sys.argv[1] == "open" else resolve_incident
    action(datetime.now(timezone.utc))

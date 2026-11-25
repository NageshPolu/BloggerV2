"""Fail-closed gate: never republish because public HTML is rate-limited.

This gate reads evidence from the exact completed scheduled watchdog run.
If artifacts are unavailable, halt; do not blindly invoke the publisher.
"""
import io
import json
import os
import sys
import urllib.request
from urllib.parse import urlsplit
import zipfile

REPO = 'NageshPolu/BloggerV2'
API = f'https://api.github.com/repos/{REPO}'


def classify_reports(reports):
    """Only a documented public HTTP 429 with API-confirmed LIVE post is blocked."""
    if not reports:
        return 'EVIDENCE_UNAVAILABLE'
    statuses = {r.get('status') for r in reports}
    if 'FAIL' in statuses:
        return 'PUBLISHING_RECOVERY_ALLOWED'
    if 'BLOCKED' in statuses:
        if all(r.get('status') == 'COMPLETE' or
               (r.get('status') == 'BLOCKED' and
                r.get('reason') == 'PUBLIC_HTTP_429' and
                r.get('verified_by_blogger_api') is True and
                r.get('public_html_verified') is False and
                str(r.get('post_id', '')).isdigit() and
                r.get('url', '').startswith('https://www.nageshpolu.com/'))
               for r in reports):
            return 'PUBLIC_VERIFICATION_BLOCKED'
        return 'EVIDENCE_UNAVAILABLE'
    return 'EVIDENCE_UNAVAILABLE'



def missing_slot_targets(reports):
    """Return verified missing Blogger slot labels, never LIVE/public-429 slots."""
    import datetime
    dates = set()
    slots = []
    for item in reports:
        if item.get('status') != 'FAIL':
            continue
        slot, date = item.get('slot'), item.get('date')
        if slot not in ('morning', 'evening') or not isinstance(date, str):
            continue
        try:
            datetime.date.fromisoformat(date)
        except ValueError:
            continue
        expected_error = (f'{slot} SLA missed: no Blogger post exists for '
                          f'v2-{date}-{slot}')
        if item.get('error') != expected_error:
            continue
        dates.add(date)
        if slot not in slots:
            slots.append(slot)
    if not slots or len(dates) != 1:
        return None
    return (next(iter(dates)), [s for s in ('morning', 'evening') if s in slots])


class SafeGitHubRedirect(urllib.request.HTTPRedirectHandler):
    """Do not forward GitHub API credentials to signed artifact/log hosts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != 'https':
            raise RuntimeError('Refusing non-HTTPS GitHub evidence redirect')
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None and target.hostname != urlsplit(req.full_url).hostname:
            for key in list(redirected.headers):
                if key.lower() in ('authorization', 'cookie'):
                    del redirected.headers[key]
        return redirected


def api_get(url, token):
    request = urllib.request.Request(url, headers={
        'Accept': 'application/vnd.github+json',
        'Authorization': 'Bearer ' + token,
        'User-Agent': 'BloggerV2-Watchdog-Recovery/1.0',
        'X-GitHub-Api-Version': '2022-11-28'
    })
    with urllib.request.build_opener(SafeGitHubRedirect()).open(request, timeout=20) as response:
        return response.read(2_000_000)


def originating_reports(run_id, token):
    if not run_id.isdigit() or not token:
        raise RuntimeError('Missing exact originating run ID or GitHub Actions read permission')
    artifacts = json.loads(api_get(
        f'{API}/actions/runs/{run_id}/artifacts?per_page=100', token
    )).get('artifacts', [])
    matching = [a for a in artifacts
                if a.get('name') == f'v3-watchdog-{run_id}'
                and not a.get('expired')]
    if len(matching) != 1:
        raise RuntimeError('Expected one retained watchdog evidence artifact')
    archive = api_get(f"{API}/actions/artifacts/{matching[0]['id']}/zip", token)
    reports = []
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        for name in z.namelist():
            filename = name.rsplit('/', 1)[-1]
            if filename.startswith('watchdog-') and filename.endswith('.json') and filename != 'watchdog-failure.json':
                reports.append(json.loads(z.read(name).decode('utf-8')))
    return reports



def reports_from_job_logs(run_id, token):
    """Read only the exact originating watchdog verify job when artifact download fails.

    GitHub's artifact ZIP endpoint can fail on its redirect even when the
    evidence exists. Job logs provide a separate, read-only evidence path.
    Never infer a missing publication from an unavailable or partial log.
    """
    import re
    jobs = json.loads(api_get(
        f'{API}/actions/runs/{run_id}/jobs?per_page=100', token
    )).get('jobs', [])
    verified = [j for j in jobs if j.get('name') == 'verify'
                and j.get('conclusion') == 'failure'
                and str(j.get('run_id', run_id)) == run_id]
    if len(verified) != 1:
        raise RuntimeError('Exact failed watchdog verify job unavailable')
    raw = api_get(f"{API}/actions/jobs/{verified[0]['id']}/logs", token)
    reports = []
    for line in raw.decode('utf-8', errors='replace').splitlines():
        match = re.search(r'\{\s*"status"\s*:\s*"(?:FAIL|BLOCKED|COMPLETE)"[^\n]*\}', line)
        if not match:
            continue
        try:
            report = json.loads(match.group(0))
        except ValueError:
            continue
        if report.get('status') in ('FAIL', 'BLOCKED', 'COMPLETE') and report.get('slot') in ('morning', 'evening'):
            reports.append(report)
    # Fail closed on incomplete or contradictory evidence.
    slots = [r['slot'] for r in reports]
    if not reports or len(slots) != len(set(slots)):
        raise RuntimeError('Incomplete or ambiguous watchdog log evidence')
    return reports

def main():
    try:
        run_id = os.environ.get('WATCHDOG_RUN_ID', '')
        token = os.environ.get('GH_TOKEN', '')
        try:
            reports = originating_reports(run_id, token)
        except Exception as artifact_error:
            print('Artifact evidence retrieval unavailable (' + type(artifact_error).__name__ + '); checking exact watchdog job logs.', file=sys.stderr)
            reports = reports_from_job_logs(run_id, token)
        state = classify_reports(reports)
    except Exception as exc:
        print('RECOVERY_BLOCKED: watchdog evidence unavailable; no blind publisher run. ' +
              type(exc).__name__, file=sys.stderr)
        return 1
    print('Watchdog failure classification: ' + state)
    if state == 'PUBLISHING_RECOVERY_ALLOWED':
        targets = missing_slot_targets(reports)
        if not targets:
            print('RECOVERY_BLOCKED: no exact missing Blogger labels in watchdog evidence; '
                  'do not retry LIVE or merely public-429 posts.', file=sys.stderr)
            return 1
        date, slots = targets
        output = os.getenv('GITHUB_OUTPUT')
        if output:
            with open(output, 'a', encoding='utf-8') as file:
                file.write('missing_date=' + date + '\\n')
                file.write('missing_slots=' + ','.join(slots) + '\\n')
        print('Recovery targets:', date, ','.join(slots))
        return 0
    if state == 'PUBLIC_VERIFICATION_BLOCKED':
        print('LIVE post already confirmed by Blogger API; public HTML HTTP 429 remains unresolved. '
              'Do not republish or mark public verification green.', file=sys.stderr)
    else:
        print('Recovery evidence incomplete; preserve failure, do not auto-publish.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())

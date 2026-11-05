"""Fail-closed gate: never republish because public HTML is rate-limited.

This gate reads evidence from the exact completed scheduled watchdog run.
If artifacts are unavailable, halt; do not blindly invoke the publisher.
"""
import io
import json
import os
import sys
import urllib.request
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


def api_get(url, token):
    request = urllib.request.Request(url, headers={
        'Accept': 'application/vnd.github+json',
        'Authorization': 'Bearer ' + token,
        'User-Agent': 'BloggerV2-Watchdog-Recovery/1.0',
        'X-GitHub-Api-Version': '2022-11-28'
    })
    with urllib.request.urlopen(request, timeout=20) as response:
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


def main():
    try:
        state = classify_reports(originating_reports(
            os.environ.get('WATCHDOG_RUN_ID', ''),
            os.environ.get('GH_TOKEN', '')
        ))
    except Exception as exc:
        print('RECOVERY_BLOCKED: watchdog evidence unavailable; no blind publisher run. ' +
              type(exc).__name__, file=sys.stderr)
        return 1
    print('Watchdog failure classification: ' + state)
    if state == 'PUBLISHING_RECOVERY_ALLOWED':
        return 0
    if state == 'PUBLIC_VERIFICATION_BLOCKED':
        print('LIVE post already confirmed by Blogger API; public HTML HTTP 429 remains unresolved. '
              'Do not republish or mark public verification green.', file=sys.stderr)
    else:
        print('Recovery evidence incomplete; preserve failure, do not auto-publish.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())

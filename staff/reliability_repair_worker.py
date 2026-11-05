"""Bounded autonomous GitHub repair worker.

A scheduled watchdog failure triggers diagnosis. Only exact known-safe workflow
patches are eligible. All changes go to a PR; main is never modified here.
"""
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

from staff.watchdog_failure_gate import originating_reports, classify_reports

REPO = 'NageshPolu/BloggerV2'
API = 'https://api.github.com/repos/' + REPO
ALLOWLIST = frozenset({
    '.github/workflows/auto-recovery.yml',
    '.github/workflows/staff-dashboard.yml',
})
MAX_BYTES = 25000


def candidate_patch(path, original, incident):
    """Pure, reviewable patches. No model-generated arbitrary code execution."""
    if path not in ALLOWLIST:
        return None
    if path.endswith('/auto-recovery.yml') and incident == 'MISSING_GROQ_FORWARDING':
        anchor = '      GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}'
        addition = '      GROQ_API_KEY: ${{ secrets.GROQ_API_KEY }}'
        if original.count(anchor) == 1 and addition not in original:
            return original.replace(anchor, anchor + '\n' + addition)
    if path.endswith('/staff-dashboard.yml') and incident == 'MISSING_ACTIONS_READ':
        anchor = 'permissions:\n  contents: read'
        if original.count(anchor) == 1 and '  actions: read' not in original:
            return original.replace(anchor, anchor + '\n  actions: read')
    return None


def classify_incident(reports):
    # Blogger API-confirmed LIVE posts blocked by public HTTP 429 must never
    # initiate code changes or another publishing attempt.
    state = classify_reports(reports)
    if state == 'PUBLIC_VERIFICATION_BLOCKED':
        return 'PUBLIC_SITE_RATE_LIMIT'
    if state == 'PUBLISHING_RECOVERY_ALLOWED':
        return 'MISSING_POST_GUARDED_RECOVERY'
    # Only explicit machine-generated error codes qualify for code repairs.
    # Free-text logs and model recommendations never authorize writes.
    if len(reports) == 1 and reports[0].get('status') == 'FAIL':
        code = reports[0].get('repair_code')
        if code in ('MISSING_GROQ_FORWARDING', 'MISSING_ACTIONS_READ'):
            return code
    return 'INSUFFICIENT_EVIDENCE'


def api(method, path, payload=None):
    token = os.environ.get('GH_TOKEN', '')
    if not token:
        raise RuntimeError('Missing GitHub token')
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(API + path, data=data, method=method,
        headers={'Authorization': 'Bearer ' + token,
                 'Accept': 'application/vnd.github+json',
                 'X-GitHub-Api-Version': '2022-11-28',
                 'User-Agent': 'BloggerV2-Reliability-Worker/1.0',
                 **({'Content-Type': 'application/json'} if data else {})})
    with urllib.request.urlopen(request, timeout=20) as response:
        body = response.read(2000000)
        return json.loads(body) if body else {}


def propose_patch(path, incident, run_id):
    if path not in ALLOWLIST or not run_id.isdigit():
        raise ValueError('Invalid repair scope')
    encoded = urllib.parse.quote(path, safe='/')
    record = api('GET', '/contents/' + encoded + '?ref=main')
    if record.get('encoding') != 'base64':
        raise RuntimeError('GitHub content encoding unexpected')
    original = base64.b64decode(record['content']).decode('utf-8')
    updated = candidate_patch(path, original, incident)
    if updated is None:
        return 'NO_APPLICABLE_PATCH'
    if updated == original or len(updated.encode()) > MAX_BYTES:
        raise RuntimeError('Patch size or diff invalid')
    branch = 'repair/watchdog-' + run_id + '-' + incident.lower().replace('_', '-')
    # Idempotency: do not recreate a PR or force-update a previously attempted branch.
    prs = api('GET', '/pulls?state=all&head=NageshPolu:' +
              urllib.parse.quote(branch, safe='') + '&per_page=20')
    if prs:
        return 'ALREADY_PROPOSED ' + prs[0]['html_url']
    main = api('GET', '/git/ref/heads/main')
    try:
        api('POST', '/git/refs', {'ref': 'refs/heads/' + branch,
                                'sha': main['object']['sha']})
    except urllib.error.HTTPError as exc:
        if exc.code == 422:
            return 'BRANCH_EXISTS_REVIEW_REQUIRED'
        raise
    api('PUT', '/contents/' + encoded, {
        'message': 'Apply allowlisted reliability repair: ' + incident,
        'content': base64.b64encode(updated.encode()).decode(),
        'sha': record['sha'], 'branch': branch,
    })
    pr = api('POST', '/pulls', {
        'title': 'Reliability: ' + incident.replace('_', ' ').title(),
        'head': branch, 'base': 'main',
        'body': ('Deterministic, allowlisted workflow-only patch based on '
                 'scheduled watchdog run ' + run_id +
                 '. Automated regression tests must pass before review. '
                 'No automatic merge, production deployment, publishing, '
                 'cron change, or bypass of editorial checks.'),
        'draft': False,
    })
    return 'PR_CREATED ' + pr['html_url']


def main():
    run_id = os.environ.get('WATCHDOG_RUN_ID', '')
    if not run_id.isdigit():
        raise RuntimeError('Invalid watchdog run ID')
    reports = originating_reports(run_id, os.environ.get('GH_TOKEN', ''))
    incident = classify_incident(reports)
    print('Watchdog incident classification:', incident)
    if incident in ('PUBLIC_SITE_RATE_LIMIT', 'MISSING_POST_GUARDED_RECOVERY',
                    'INSUFFICIENT_EVIDENCE'):
        # Existing auto-recovery handles real missing posts; rate limits
        # require verification, not blind workflow mutations.
        print('NO_CODE_CHANGE: diagnostics recorded; no justified patch')
        return 0
    # Only explicit structured diagnostic codes can trigger these exact patches.
    repair_paths = {
        'MISSING_GROQ_FORWARDING': '.github/workflows/auto-recovery.yml',
        'MISSING_ACTIONS_READ': '.github/workflows/staff-dashboard.yml',
    }
    if incident not in repair_paths:
        raise RuntimeError('Unrecognized incident; fail closed')
    print(propose_patch(repair_paths[incident], incident, run_id))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print('REPAIR_WORKER_BLOCKED:', type(exc).__name__, file=sys.stderr)
        sys.exit(1)

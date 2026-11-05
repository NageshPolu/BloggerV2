"""Read-only GitHub Actions telemetry; no GitHub token or Blogger credentials required."""
import json
import os
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = 'NageshPolu/BloggerV2'
API = 'https://api.github.com/repos/' + REPO + '/actions/runs?per_page=100'
OUTPUT = Path(__file__).resolve().parent / 'telemetry.json'
ALLOWED = {'Content Agent V3 Publisher', 'Content Agent V3 Watchdog',
           'BloggerV2 Regression Tests', 'Build AI Staff Command Center',
           'BloggerV2 Automatic SLA Recovery'}

def collect(payload, now=None):
    now = now or datetime.now(timezone.utc)
    runs = []
    for item in payload.get('workflow_runs', []):
        if item.get('name') not in ALLOWED:
            continue
        runs.append({
            'id': int(item['id']), 'name': item['name'],
            'status': item.get('status'), 'conclusion': item.get('conclusion'),
            'event': item.get('event'), 'created_at': item.get('created_at'),
            'url': 'https://github.com/' + REPO + '/actions/runs/' + str(int(item['id'])),
        })
    latest = {}
    for run in runs:
        if run['name'] not in latest:
            latest[run['name']] = run
    return {'generated_at': now.isoformat(), 'source': API,
            'runs': runs, 'latest': latest,
            'note': 'GitHub Actions status only; no proof of published article or revenue.'}

def main():
    request = urllib.request.Request(API, headers={
        'Accept': 'application/vnd.github+json',
        'User-Agent': 'BloggerV2-Staff-Telemetry/1.0'})
    token = os.getenv('GITHUB_TOKEN')
    if token:
        request.add_header('Authorization', 'Bearer ' + token)
    with urllib.request.urlopen(request, timeout=20) as response:
        payload = json.load(response)
    result = collect(payload)
    OUTPUT.write_text(json.dumps(result, indent=2) + '\n')
    print('Recorded', len(result['runs']), 'workflow runs')

if __name__ == '__main__':
    main()

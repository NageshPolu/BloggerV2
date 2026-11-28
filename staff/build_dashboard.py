"""Build an evidence-based, static, read-only staff command center."""
import html
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / 'staff' / 'index.html'
ROLES = ROOT / 'staff' / 'roles.json'
STREAMS = [
    ('SAP SuccessFactors daily', '07:00 Amsterdam', 'GitHub Actions publisher'),
    ('AI daily', '17:00 Amsterdam', 'GitHub Actions publisher'),
    ('Breaking news radar', 'Hourly', 'External ChatGPT automation; not verified by this dashboard'),
]

def render(roles, generated, telemetry=None, analytics=None):
    analytics = analytics or {}
    traffic = analytics.get('traffic', {'status': 'not_connected'})
    adsense = analytics.get('adsense', {'status': 'not_connected'})
    traffic_text = ('Verified GA4: ' + str(traffic.get('sessions')) + ' sessions, ' + str(traffic.get('users')) + ' users, ' + str(traffic.get('pageviews')) + ' pageviews over last 7 completed days.') if traffic.get('status') == 'verified' else 'GA4 status: ' + str(traffic.get('status'))
    revenue_text = ('Verified AdSense API: ' + str(adsense.get('estimated_earnings')) + ' ' + str(adsense.get('currency')) + ' estimated earnings, ' + str(adsense.get('impressions')) + ' impressions over last 7 completed days.') if adsense.get('status') == 'verified' else 'AdSense status: ' + str(adsense.get('status'))
    telemetry = telemetry or {}
    latest = telemetry.get('latest', {})
    live_rows = ''.join('<tr><td>' + html.escape(name) + '</td><td>' +
        html.escape(str(run.get('conclusion') or run.get('status') or 'unknown')) +
        '</td><td><a href="' + html.escape(run['url'], quote=True) + '">Inspect run</a></td></tr>'
        for name, run in latest.items())
    live_panel = ('<table><tr><th>Workflow</th><th>Latest result</th><th>Evidence</th></tr>' + live_rows + '</table>') if live_rows else '<p>Telemetry unavailable. No operational status inferred.</p>'
    cards = ''.join(
        '<article class="staff"><span class="state ' + html.escape(role['status']) + '">' +
        html.escape(role['status'].upper()) + '</span><h3>' +
        html.escape(role['name']) + '</h3><p>' + html.escape(role['team']) +
        '</p><small>Pipeline: ' + html.escape(role['stage']) + '</small></article>'
        for role in roles)
    streams = ''.join('<tr><td>' + html.escape(name) + '</td><td>' +
                      html.escape(cadence) + '</td><td>' + html.escape(owner) +
                      '</td></tr>' for name, cadence, owner in STREAMS)
    counts = {key: sum(role['status'] == key for role in roles)
              for key in ('implemented', 'external', 'planned')}
    return '''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>BloggerV2 | AI Staff Command Center</title>
<style>
:root{color-scheme:dark;font-family:system-ui,-apple-system,sans-serif;background:#0b1020;color:#edf1fa}
*{box-sizing:border-box}body{margin:0 auto;max-width:1240px;padding:32px 24px}
header{display:flex;justify-content:space-between;gap:20px;flex-wrap:wrap;align-items:center}
h1{font-size:clamp(1.8rem,4vw,3rem);letter-spacing:-.04em;margin:.3em 0}
p,small{color:#aab7d0}a{color:#a7d5ff}nav{display:flex;gap:8px;flex-wrap:wrap;margin:24px 0}
nav a{border:1px solid #33415c;border-radius:12px;padding:10px 14px;text-decoration:none}
section{margin:32px 0}h2{font-size:1.25rem}
.stats,.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}
.staff,.metric,.panel{border:1px solid #263650;border-radius:18px;padding:20px;background:#121c30}
.staff h3{margin:12px 0 4px}.state{font-size:.7rem;font-weight:700;letter-spacing:.06em}
.implemented{color:#77d8b3}.external{color:#f3cb80}.planned{color:#b9c4d6}
.metric strong{display:block;font-size:2rem;margin-top:8px}
table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:14px 8px;border-bottom:1px solid #30405a}
.notice{border-left:3px solid #f3cb80;padding-left:16px}
</style></head><body>
<header><div><small>OPERATIONS / BLOGGERV2</small><h1>AI Staff Command Center</h1>
<p>Evidence-based staff registry, publishing workflows and operational links.</p></div>
<div><small>Snapshot generated: ''' + html.escape(generated) + ''' UTC</small></div></header>
<p class="notice">Read-only snapshot. Roles describe implemented pipeline stages, external automations or planned capabilities; they are not independently running AI employees. No secrets or private analytics are included.</p>
<nav><a href="#staff">AI Staff</a><a href="#workflows">Workflows</a><a href="#editorial">Editorial</a><a href="#reliability">Reliability</a><a href="#growth">Growth</a><a href="#revenue">Revenue</a></nav>
<div class="stats">''' + ''.join('<div class="metric"><small>' + key.title() +
'<strong>' + str(count) + '</strong></small></div>' for key,count in counts.items()) + '''</div>
<section id="staff"><h2>AI Staff</h2><div class="grid">''' + cards + '''</div></section>
<section id="workflows"><h2>Publishing Workflows</h2><div class="panel"><table><thead><tr><th>Stream</th><th>Cadence</th><th>Execution</th></tr></thead><tbody>''' + streams + '''</tbody></table></div></section>
<section id="editorial"><h2>Editorial</h2><div class="panel"><p>Evidence-backed drafting, independent review, duplicate prevention and article-length checks are implemented in the existing publisher. This dashboard does not claim live editorial queue visibility.</p></div></section>
<section id="reliability"><h2>Reliability &amp; Auto Troubleshooter</h2><div class="panel"><p>The Auto Troubleshooter is the existing GitHub Actions recovery worker: a failed scheduled publication watchdog triggers a bounded recovery run. It runs regression tests, reconciles the current Blogger slot using the guarded idempotent publisher, and retains evidence. Unsupported historical backfills, inaccessible public URLs, and failed editorial gates remain blockers rather than silently forcing publication.</p>''' + live_panel + '''<a href="https://github.com/NageshPolu/BloggerV2/actions">Open GitHub Actions</a></div></section>
<section id="growth"><h2>Growth</h2><div class="panel">''' + html.escape(traffic_text) + '''<p>Authoritative connected reporting: <a href="https://docs.google.com/spreadsheets/d/1ZordcncXwrROyLNJhonu1W64EBoukQJDsCWlg9p0roQ/edit">Google Sheets performance dashboard (AdSense, GA4, Search Console)</a>. The separate GitHub reporter may be unavailable; do not mistake that for disconnected source accounts.</p></div></section>
<section id="revenue"><h2>Revenue</h2><div class="panel">''' + html.escape(revenue_text) + '''<p>Target: €3,000/day in AdSense revenue. Currency conversion and actual achievement require verified same-period figures; no guaranteed forecast.</p></div></section>
</body></html>'''

def main():
    roles = json.loads(ROLES.read_text())
    assert len({r['id'] for r in roles}) == len(roles)
    telemetry_file = ROOT / 'staff' / 'telemetry.json'
    telemetry = json.loads(telemetry_file.read_text()) if telemetry_file.exists() else {}
    analytics_file = ROOT / 'staff' / 'analytics.json'
    analytics = json.loads(analytics_file.read_text()) if analytics_file.exists() else {}
    OUTPUT.write_text(render(roles, datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M'), telemetry, analytics), encoding='utf-8')
    print('Created', OUTPUT)

if __name__ == '__main__':
    main()

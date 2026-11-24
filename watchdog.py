"""Independent Blogger publication watchdog for Content Agent V3."""
import html
import json
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from agent import AMSTERDAM, Blogger, http, single_post, target_time, verified_post

REPORT = Path('reports')


class PublicVerificationBlocked(RuntimeError):
    """LIVE post confirmed by Blogger API; independent public HTML was rate-limited."""

    def __init__(self, message, *, post_id, url, title, label):
        super().__init__(message)
        self.post_id = post_id
        self.url = url
        self.title = title
        self.label = label


def expected_slot(now):
    local = now.astimezone(AMSTERDAM)
    # GitHub scheduled workflows can start hours late. Never report a
    # successful watchdog run merely because the 90-minute window expired.
    # Check the most recent due slot for the current Amsterdam calendar day.
    for slot in ('evening', 'morning'):
        target = target_time(local.date().isoformat(), slot)
        minutes = (local - target).total_seconds() / 60
        if minutes >= (5 if slot == 'evening' else 15):
            return slot
    return None


def verify_slot(blog, slot, now, date=None):
    date = date or now.astimezone(AMSTERDAM).date().isoformat()
    label = 'v2-' + date + '-' + slot  # retained for continuity with existing idempotency labels
    matches = blog.posts(label)
    post = single_post(matches)
    if not post:
        raise RuntimeError(f'{slot} SLA missed: no Blogger post exists for {label}')
    post_id = str(post['id'])
    current = blog.call('/posts/' + post_id, query={'view': 'ADMIN'})
    if not verified_post(current, post_id):
        raise RuntimeError(f'{slot} SLA missed: Blogger post {post_id} is not verified LIVE')
    try:
        # A normal browser identity reduces false positives from edge anti-bot rules.
        # agent.http already applies bounded GET retries for HTTP 429.
        page = http(current['url'], headers={
            'User-Agent': 'Mozilla/5.0 (compatible; BloggerV2Watchdog/1.0; +https://www.nageshpolu.com/)',
            'Accept': 'text/html,application/xhtml+xml',
        })
    except RuntimeError as exc:
        if ' HTTP 429' in str(exc):
            raise PublicVerificationBlocked(
                f'{slot} public verification blocked by HTTP 429; Blogger API confirms LIVE post {post_id}',
                post_id=post_id, url=current['url'], title=current['title'], label=label,
            ) from exc
        raise
    public = html.unescape(page.decode('utf-8', errors='replace'))
    if html.unescape(current['title']) not in public:
        raise RuntimeError(f'{slot} verification failed: public URL does not contain exact title')
    return {'status': 'COMPLETE', 'slot': slot, 'post_id': post_id,
            'url': current['url'], 'title': current['title'], 'label': label}


def due_checks(now):
    """Verify every due slot, not only the most recent one."""
    local = now.astimezone(AMSTERDAM)
    date = local.date().isoformat()
    # Alert five minutes after the promised 17:00 slot: on 24 Nov the
    # 17:06 CET watchdog passed despite no evening post because the prior
    # 15-minute grace period had not expired. Preserve morning's grace.
    due = [(slot, date) for slot in ('morning', 'evening')
           if local >= target_time(date, slot) +
           timedelta(minutes=5 if slot == 'evening' else 15)]
    if due:
        return due
    # After local midnight, inspect both slots from yesterday until today's
    # morning deadline. This avoids a delayed watchdog silently passing.
    if local < target_time(date, 'morning') + timedelta(minutes=15):
        yesterday = (local.date() - timedelta(days=1)).isoformat()
        return [('morning', yesterday), ('evening', yesterday)]
    return []


def main():
    now = datetime.now(timezone.utc)
    checks = due_checks(now)
    if not checks:
        print('Outside watchdog verification window; no action.')
        return
    blog = Blogger()
    REPORT.mkdir(exist_ok=True)
    failures = []
    blocked = []
    for slot, date in checks:
        try:
            result = verify_slot(blog, slot, now, date)
            (REPORT / f'watchdog-{date}-{slot}.json').write_text(json.dumps(result, indent=2))
            print(json.dumps(result))
        except Exception as exc:
            if isinstance(exc, PublicVerificationBlocked):
                failure = {'status': 'BLOCKED', 'reason': 'PUBLIC_HTTP_429',
                           'slot': slot, 'date': date, 'error': str(exc),
                           'post_id': exc.post_id, 'url': exc.url,
                           'title': exc.title, 'label': exc.label,
                           'verified_by_blogger_api': True,
                           'public_html_verified': False}
            else:
                failure = {'status': 'FAIL', 'slot': slot, 'date': date, 'error': str(exc)}
            (REPORT / f'watchdog-{date}-{slot}.json').write_text(json.dumps(failure, indent=2))
            if isinstance(exc, PublicVerificationBlocked):
                blocked.append(failure)
            else:
                failures.append(failure)
            print(json.dumps(failure), file=sys.stderr)
    if blocked and os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as summary:
            summary.write('### Public HTML verification degraded (Blogger API LIVE)\\n')
            for item in blocked:
                summary.write(f"- {item['date']} {item['slot']}: HTTP 429, public HTML unverified; no republish.\\n")
    if blocked:
        print(json.dumps({'status': 'DEGRADED',
                          'reason': 'PUBLIC_HTML_UNVERIFIED',
                          'verified_by_blogger_api': True,
                          'public_html_verified': False,
                          'blocked_slots': [item['slot'] for item in blocked]}))
    if failures:
        raise RuntimeError('Publication SLA failed: ' + '; '.join(
            f"{item['date']} {item['slot']}: {item['error']}" for item in failures))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        REPORT.mkdir(exist_ok=True)
        (REPORT / 'watchdog-failure.json').write_text(json.dumps({'status':'FAIL','error':str(exc)}, indent=2))
        print('FAIL: ' + str(exc), file=sys.stderr)
        sys.exit(1)

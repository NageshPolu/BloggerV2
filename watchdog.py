"""Independent Blogger publication watchdog for Content Agent V3."""
import html
import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from agent import AMSTERDAM, Blogger, http, single_post, target_time, verified_post

REPORT = Path('reports')


def expected_slot(now):
    local = now.astimezone(AMSTERDAM)
    # GitHub scheduled workflows can start hours late. Never report a
    # successful watchdog run merely because the 90-minute window expired.
    # Check the most recent due slot for the current Amsterdam calendar day.
    for slot in ('evening', 'morning'):
        target = target_time(local.date().isoformat(), slot)
        minutes = (local - target).total_seconds() / 60
        if minutes >= 15:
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
    public = html.unescape(http(current['url']).decode('utf-8', errors='replace'))
    if html.unescape(current['title']) not in public:
        raise RuntimeError(f'{slot} verification failed: public URL does not contain exact title')
    return {'status': 'COMPLETE', 'slot': slot, 'post_id': post_id,
            'url': current['url'], 'title': current['title'], 'label': label}


def main():
    now = datetime.now(timezone.utc)
    slot = expected_slot(now)
    previous_date = None
    if not slot:
        local = now.astimezone(AMSTERDAM)
        # A severely delayed evening watchdog can arrive after local midnight.
        # Verify yesterday's evening slot until today's morning SLA is due;
        # otherwise a green run would conceal yesterday's missing publication.
        morning_sla = target_time(local.date().isoformat(), 'morning') + timedelta(minutes=15)
        if local < morning_sla:
            slot = 'evening'
            previous_date = (local.date() - timedelta(days=1)).isoformat()
        else:
            print('Outside watchdog verification window; no action.')
            return
    blog = Blogger()
    result = (verify_slot(blog, slot, now, previous_date) if previous_date
              else verify_slot(blog, slot, now))
    REPORT.mkdir(exist_ok=True)
    (REPORT / f'watchdog-{slot}.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        REPORT.mkdir(exist_ok=True)
        (REPORT / 'watchdog-failure.json').write_text(json.dumps({'status':'FAIL','error':str(exc)}, indent=2))
        print('FAIL: ' + str(exc), file=sys.stderr)
        sys.exit(1)

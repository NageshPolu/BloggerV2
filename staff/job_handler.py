"""Isolated, allowlisted handlers. A successful process is not publication proof."""
import argparse
import json
import os
import sys
import time
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

import agent
import publisher_guard
import watchdog
from staff.job_queue import JobQueue


class PermanentJobError(RuntimeError):
    pass


def validate_payload(payload):
    if set(payload) != {'date', 'slot'} or payload['slot'] not in ('morning', 'evening'):
        raise PermanentJobError('invalid_payload')
    if date.fromisoformat(payload['date']).isoformat() != payload['date']:
        raise PermanentJobError('invalid_date')


def verify_hosted_owner():
    """Fail closed unless GitHub and this host agree on the sole publication owner."""
    if os.environ.get('BLOGGER_PUBLISH_OWNER') != 'hosted':
        raise PermanentJobError('hosted_owner_not_enabled')
    token = os.environ.get('GITHUB_STAFF_TOKEN', '').strip()
    if not token:
        raise PermanentJobError('missing_github_worker_credential')
    req = urllib.request.Request(
        'https://api.github.com/repos/NageshPolu/BloggerV2/actions/variables/BLOGGER_PUBLISH_OWNER',
        headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
                 'User-Agent': 'BloggerV2-HostedWorker/1.0'})
    with urllib.request.urlopen(req, timeout=15) as response:
        value = json.load(response).get('value')
    if value != 'hosted':
        raise PermanentJobError('github_publisher_still_owns_writes')


def assert_write_allowed(payload, queue, job_id, owner, now=None):
    supplied_now = now
    now = now or datetime.now(timezone.utc)
    if payload['date'] != now.astimezone(agent.AMSTERDAM).date().isoformat():
        raise PermanentJobError('historical_publication_unsupported')
    job = queue.get(job_id)
    if not job or job['state'] != 'running' or job['worker'] != owner or job['lease_until'] <= now.timestamp():
        raise PermanentJobError('lease_lost')
    verify_hosted_owner()
    # Recheck after the remote ownership request, which can span midnight or lease expiry.
    current = supplied_now or datetime.now(timezone.utc)
    current_job = queue.get(job_id)
    if payload['date'] != current.astimezone(agent.AMSTERDAM).date().isoformat():
        raise PermanentJobError('historical_publication_unsupported')
    if not current_job or current_job['state'] != 'running' or current_job['worker'] != owner or current_job['lease_until'] <= current.timestamp():
        raise PermanentJobError('lease_lost')


def handle(kind, payload, queue, job_id, owner):
    if kind == 'probe':
        return {'status': 'LOCAL_OK', 'publication_verified': False}
    if kind not in ('publish_slot', 'verify_slot'):
        raise PermanentJobError('unknown_job_kind')
    validate_payload(payload)
    required = ('GOOGLE_CLIENT_ID', 'GOOGLE_CLIENT_SECRET', 'BLOGGER_REFRESH_TOKEN', 'BLOGGER_BLOG_ID')
    if any(not os.environ.get(k) for k in required):
        raise PermanentJobError('missing_blogger_credentials')
    if kind == 'publish_slot':
        # Install deterministic source/topic guards exactly once in this subprocess.
        publisher_guard.install()
        assert_write_allowed(payload, queue, job_id, owner)

        class FencedBlogger(agent.Blogger):
            def call(self, path='', method='GET', data=None, query=None):
                if method != 'GET':
                    assert_write_allowed(payload, queue, job_id, owner)
                return super().call(path, method, data, query)

        blog = FencedBlogger()
    else:
        blog = agent.Blogger()
    from urllib.parse import urlparse
    if urlparse(blog.call().get('url', '')).hostname not in ('nageshpolu.com', 'www.nageshpolu.com'):
        raise PermanentJobError('wrong_blogger_destination')
    now = datetime.now(timezone.utc)
    if kind == 'publish_slot':
        if payload['date'] != now.astimezone(agent.AMSTERDAM).date().isoformat():
            raise PermanentJobError('historical_publication_unsupported')
        # Enqueued only after target time, so success must be a verified live result.
        if now < agent.target_time(payload['date'], payload['slot']):
            raise PermanentJobError('publication_not_due')
        result = agent.run_slot(blog, payload['slot'], now)
    else:
        result = watchdog.verify_slot(blog, payload['slot'], now, payload['date'])
    if result.get('status') not in ('PASS', 'COMPLETE') or not result.get('post_id') or not result.get('url'):
        raise RuntimeError('publication_receipt_unverified')
    return {**result, 'date': payload['date'], 'slot': payload['slot'], 'publication_verified': True}


def failure_result(exc):
    # Do not persist raw provider responses, credentials, prompts or HTTP headers.
    if isinstance(exc, PermanentJobError):
        return {'status': 'FAIL', 'reason': str(exc), 'permanent': True}
    if isinstance(exc, watchdog.PublicVerificationBlocked):
        return {'status': 'BLOCKED', 'reason': 'public_readback_http_429',
                'permanent': False, 'publication_verified': False,
                'blogger_api_live': True, 'post_id': exc.post_id, 'url': exc.url}
    text = str(exc)
    reason = ('http_429' if '429' in text else 'authentication_or_permission' if
              any(x in text for x in ('401', '403')) else 'publication_missing' if
              'SLA missed' in text else 'guard_or_handler_failure')
    return {'status': 'FAIL', 'reason': reason, 'exception_type': type(exc).__name__, 'permanent': False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', required=True)
    parser.add_argument('--job-id', required=True, type=int)
    parser.add_argument('--owner', required=True)
    parser.add_argument('--result', required=True)
    args = parser.parse_args()
    queue = JobQueue(args.db)
    job = queue.get(args.job_id)
    if not job or job['worker'] != args.owner or job['state'] != 'running' or job['lease_until'] <= time.time():
        result = {'status': 'FAIL', 'reason': 'lease_lost', 'permanent': True}
    else:
        try:
            result = handle(job['kind'], json.loads(job['payload']), queue, args.job_id, args.owner)
        except Exception as exc:
            result = failure_result(exc)
    target = Path(args.result)
    temp = target.with_suffix('.tmp')
    temp.write_text(json.dumps(result))
    temp.replace(target)
    return 0 if result.get('status') in ('PASS', 'COMPLETE', 'LOCAL_OK') else 1


if __name__ == '__main__':
    sys.exit(main())

"""Supervised single-host queue worker. Default mode only verifies existing posts."""
import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent import AMSTERDAM, target_time
from staff.job_queue import JobQueue

ROOT = Path(__file__).resolve().parents[1]


def schedule(queue, now, mode):
    local = now.astimezone(AMSTERDAM)
    day = local.date().isoformat()
    due = [slot for slot in ('morning', 'evening') if local >= target_time(day, slot)]
    if mode == 'publish':
        for slot in due:
            queue.enqueue('publish:' + day + ':' + slot, 'publish_slot',
                          {'date': day, 'slot': slot}, now=now.timestamp())
    # Past-day work is verification-only, never silently published under today's key.
    checks = [(day, s) for s in due if local >= target_time(day, s) + timedelta(minutes=15)]
    if local < target_time(day, 'morning') + timedelta(minutes=15):
        yesterday = (local.date() - timedelta(days=1)).isoformat()
        checks += [(yesterday, s) for s in ('morning', 'evening')]
    bucket = int(now.timestamp() // 900)
    for date, slot in checks:
        queue.enqueue(f'verify:{date}:{slot}:{bucket}', 'verify_slot',
                      {'date': date, 'slot': slot}, max_attempts=3, now=now.timestamp())


@contextmanager
def singleton(path):
    """The child inherits the lock, fencing an orphaned child after parent SIGKILL."""
    with open(path, 'a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError('another_worker_owns_this_database') from exc
        yield lock.fileno()
        # Do not explicitly unlock: inherited children must retain their lock.


def atomic_json(path, value):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, indent=2))
    temp.replace(path)


class Worker:
    def __init__(self, queue, state_dir, *, mode='verify', lease=120, heartbeat=20,
                 timeout=1500, stop=None, lock_fd=None):
        if mode not in ('verify', 'publish') or not 0 < heartbeat < lease / 2 or timeout <= 0:
            raise ValueError('invalid_worker_configuration')
        self.queue = queue
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.mode, self.lease, self.heartbeat, self.timeout = mode, lease, heartbeat, timeout
        self.stop = stop or threading.Event()
        self.lock_fd = lock_fd
        self.started = time.time()
        self.last_backup = 0

    def health(self, active=None):
        value = {**self.queue.health(), 'updated_at': time.time(), 'started_at': self.started,
                 'mode': self.mode, 'active_job_id': active, 'status': 'running'}
        if value['counts'].get('dead', 0):
            value['status'] = 'degraded'
        atomic_json(self.state_dir / 'health.json', value)
        return value

    @staticmethod
    def terminate(child):
        # Kill the process group, including any subprocesses the handler started.
        try:
            os.killpg(child.pid, signal.SIGTERM)
            child.wait(timeout=5)
        except ProcessLookupError:
            pass
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            child.wait(timeout=5)

    def run_one(self):
        owner = uuid.uuid4().hex  # Unique claim identity, never reused after a restart.
        job = self.queue.claim(owner, lease_seconds=self.lease)
        if job is None:
            self.health()
            return False
        job_dir = self.state_dir / 'jobs' / str(job['id']) / str(job['attempts'])
        job_dir.mkdir(parents=True, exist_ok=True)
        result_path = job_dir / 'result.json'
        # Child's relative reports/ directory is isolated and persistent for this attempt.
        env = {**os.environ, 'PYTHONPATH': str(ROOT), 'PYTHONUNBUFFERED': '1'}
        command = [sys.executable, '-m', 'staff.job_handler', '--db', str(Path(self.queue.path).resolve()),
                   '--job-id', str(job['id']), '--owner', owner, '--result', str(result_path.resolve())]
        child = None
        reason = None
        started = time.monotonic()
        next_heartbeat = started + self.heartbeat
        try:
            if self.mode != 'publish' and job['kind'] == 'publish_slot':
                raise RuntimeError('publication_disabled_in_verify_mode')
            child = subprocess.Popen(command, cwd=job_dir, env=env, start_new_session=True,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     pass_fds=() if self.lock_fd is None else (self.lock_fd,))
            self.health(job['id'])
            while child.poll() is None:
                if self.stop.wait(min(0.5, self.heartbeat)):
                    reason = 'worker_stopping'
                    break
                now = time.monotonic()
                if now - started >= self.timeout:
                    reason = 'handler_timeout'
                    break
                if now >= next_heartbeat:
                    if not self.queue.heartbeat(job['id'], owner, lease_seconds=self.lease):
                        reason = 'lease_lost'
                        break
                    self.health(job['id'])
                    next_heartbeat = now + self.heartbeat
            if reason:
                self.terminate(child)
                raise RuntimeError(reason)
            # No success can be inferred from process exit alone.
            if result_path.stat().st_size > 65536:
                raise RuntimeError('oversized_receipt')
            result = json.loads(result_path.read_text())
            success = child.returncode == 0 and (
                (job['kind'] == 'probe' and result.get('status') == 'LOCAL_OK') or
                (job['kind'] in ('publish_slot', 'verify_slot') and
                 result.get('status') in ('PASS', 'COMPLETE') and
                 result.get('publication_verified') is True and bool(result.get('post_id')) and
                 result.get('url', '').startswith(('https://www.nageshpolu.com/', 'https://nageshpolu.com/'))))
            if success:
                if not self.queue.complete(job['id'], owner, result=result):
                    raise RuntimeError('lease_lost_before_completion')
            else:
                self.queue.fail(job['id'], owner, result.get('reason', 'handler_failed'),
                                permanent=result.get('permanent') is True)
        except Exception as exc:
            if child is not None and child.poll() is None:
                self.terminate(child)
            # Never copy arbitrary exception text (which may contain secrets) to state/logs.
            safe = reason or ('publication_disabled_in_verify_mode' if
                    self.mode != 'publish' and job['kind'] == 'publish_slot' else type(exc).__name__)
            self.queue.fail(job['id'], owner, safe,
                            permanent=safe == 'publication_disabled_in_verify_mode')
        finally:
            health = self.health()
            print(json.dumps({'event': 'job_finished', 'job_id': job['id'],
                              'state': self.queue.get(job['id'])['state'],
                              'dead_jobs': health['counts'].get('dead', 0)}), flush=True)
        return True

    def backup_if_due(self):
        if time.time() - self.last_backup < 3600:
            return
        backup_dir = self.state_dir / 'backups'
        backup_dir.mkdir(exist_ok=True)
        name = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '.sqlite'
        target = backup_dir / name
        self.queue.backup(target)
        self.last_backup = time.time()
        for old in sorted(backup_dir.glob('*.sqlite'))[:-48]:
            old.unlink()

    def run(self, *, once=False, poll=5, scheduling=True):
        while not self.stop.is_set():
            if scheduling:
                schedule(self.queue, datetime.now(timezone.utc), self.mode)
            self.run_one()
            self.backup_if_due()
            if once:
                break
            self.stop.wait(poll)
        health = self.health()
        health['status'] = 'stopped'
        atomic_json(self.state_dir / 'health.json', health)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', default=os.environ.get('STAFF_QUEUE_PATH', '/var/data/bloggerv2/jobs.sqlite'))
    parser.add_argument('--mode', choices=('verify', 'publish'), default=os.environ.get('STAFF_WORKER_MODE', 'verify'))
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--no-schedule', action='store_true')
    parser.add_argument('--probe', action='store_true', help='Enqueue one local-only persistence probe')
    args = parser.parse_args()
    os.umask(0o077)
    db = Path(args.db).resolve()
    db.parent.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    with singleton(str(db) + '.lock') as fd:
        queue = JobQueue(db)
        if args.probe:
            queue.enqueue('worker-persistence-probe-v1', 'probe', {})
        Worker(queue, db.parent, mode=args.mode, stop=stop, lock_fd=fd).run(
            once=args.once, scheduling=not args.no_schedule)


if __name__ == '__main__':
    main()

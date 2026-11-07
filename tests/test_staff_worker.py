import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from staff.job_queue import JobQueue
from staff.job_handler import PermanentJobError, assert_write_allowed, handle, failure_result
from staff.worker import Worker, schedule, singleton

ROOT = Path(__file__).resolve().parents[1]


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'jobs.sqlite'
        self.q = JobQueue(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_receipt_is_durable_and_stale_owner_cannot_overwrite(self):
        row = self.q.enqueue('a', 'probe', {}, now=100)
        self.q.claim('old', lease_seconds=1, now=100)
        self.q.claim('new', now=102)
        self.assertFalse(self.q.complete(row['id'], 'old', result={'wrong': True}, now=103))
        self.assertTrue(self.q.complete(row['id'], 'new', result={'status': 'LOCAL_OK'}, now=103))
        self.assertEqual(JobQueue(self.path).receipt(row['id']), {'status': 'LOCAL_OK'})

    def test_exhausted_lease_does_not_hide_ready_work(self):
        a = self.q.enqueue('a', 'probe', {}, now=100, max_attempts=1)
        b = self.q.enqueue('b', 'probe', {}, now=101)
        self.q.claim('old', lease_seconds=1, now=100)
        self.assertEqual(self.q.claim('new', now=102)['id'], b['id'])
        self.assertEqual(self.q.get(a['id'])['state'], 'dead')

    def test_concurrent_claims_only_one_owner(self):
        self.q.enqueue('one', 'probe', {})
        barrier = threading.Barrier(3)
        results = []
        def claim(owner):
            barrier.wait()
            results.append(JobQueue(self.path).claim(owner))
        threads = [threading.Thread(target=claim, args=(str(i),)) for i in range(2)]
        for t in threads:
            t.start()
        barrier.wait()
        for t in threads:
            t.join()
        self.assertEqual(sum(r is not None for r in results), 1)

    def test_scheduler_deduplicates_and_uses_amsterdam_date(self):
        now = datetime(2026, 11, 7, 16, 30, tzinfo=timezone.utc)
        schedule(self.q, now, 'publish')
        schedule(self.q, now, 'publish')
        with self.q._db() as db:
            jobs = list(db.execute("SELECT * FROM jobs WHERE kind='publish_slot'"))
        self.assertEqual(len(jobs), 2)
        self.assertEqual({r['job_key'] for r in jobs},
                         {'publish:2026-11-07:morning', 'publish:2026-11-07:evening'})

    def test_midnight_only_verifies_yesterday(self):
        schedule(self.q, datetime(2026, 11, 7, 23, 5, tzinfo=timezone.utc), 'publish')
        with self.q._db() as db:
            jobs = list(db.execute('SELECT * FROM jobs'))
        self.assertTrue(jobs)
        self.assertTrue(all(r['kind'] == 'verify_slot' for r in jobs))
        self.assertTrue(all(json.loads(r['payload'])['date'] == '2026-11-07' for r in jobs))

    def test_verify_mode_never_creates_publish_jobs(self):
        schedule(self.q, datetime(2026, 11, 7, 20, tzinfo=timezone.utc), 'verify')
        with self.q._db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs WHERE kind='publish_slot'").fetchone()[0], 0)

    def test_date_rollover_fences_blogger_write(self):
        row = self.q.enqueue('a', 'publish_slot', {})
        claimed = self.q.claim('owner')
        with self.assertRaisesRegex(PermanentJobError, 'historical'):
            assert_write_allowed({'date': '2026-11-06', 'slot': 'morning'}, self.q,
                                 row['id'], 'owner', datetime(2026, 11, 7, 8, tzinfo=timezone.utc))

    def test_lost_lease_fences_blogger_write_before_owner_api(self):
        row = self.q.enqueue('a', 'publish_slot', {}, now=100)
        self.q.claim('owner', now=100, lease_seconds=1)
        with patch('staff.job_handler.verify_hosted_owner') as remote:
            with self.assertRaisesRegex(PermanentJobError, 'lease_lost'):
                assert_write_allowed({'date': '2026-11-07', 'slot': 'morning'}, self.q,
                                     row['id'], 'owner', datetime(2026, 11, 7, 8, tzinfo=timezone.utc))
            remote.assert_not_called()

    def test_hosted_owner_requires_both_sides(self):
        from staff.job_handler import verify_hosted_owner
        with patch.dict(os.environ, {'BLOGGER_PUBLISH_OWNER': 'github'}, clear=True):
            with self.assertRaises(PermanentJobError):
                verify_hosted_owner()
        with patch.dict(os.environ, {'BLOGGER_PUBLISH_OWNER': 'hosted'}, clear=True):
            with self.assertRaises(PermanentJobError):
                verify_hosted_owner()

    def test_unknown_handler_cannot_execute(self):
        with self.assertRaisesRegex(PermanentJobError, 'unknown_job_kind'):
            handle('shell', {'command': 'anything'}, self.q, 1, 'x')

    def test_failure_does_not_store_secret_text(self):
        result = failure_result(RuntimeError('Authorization: secret-value HTTP 403'))
        self.assertNotIn('secret-value', json.dumps(result))
        self.assertEqual(result['reason'], 'authentication_or_permission')

    def test_real_subprocess_probe_persists_once_across_worker_restart(self):
        command = [sys.executable, '-m', 'staff.worker', '--db', str(self.path),
                   '--once', '--no-schedule', '--probe']
        for _ in range(2):
            r = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=10)
            self.assertEqual(r.returncode, 0, r.stderr.decode())
        self.assertEqual(self.q.counts(), {'done': 1})
        with self.q._db() as db:
            row = dict(db.execute('SELECT * FROM jobs').fetchone())
        self.assertEqual(row['attempts'], 1)
        self.assertEqual(self.q.receipt(row['id'])['status'], 'LOCAL_OK')
        self.assertTrue(list((self.path.parent / 'backups').glob('*.sqlite')))

    def test_verify_worker_refuses_preexisting_publish_job(self):
        job = self.q.enqueue('a', 'publish_slot', {'date': '2026-11-07', 'slot': 'morning'})
        Worker(self.q, self.path.parent).run_one()
        self.assertEqual(self.q.get(job['id'])['state'], 'dead')

    def test_dead_replay_explicit_and_audited(self):
        job = self.q.enqueue('a', 'probe', {})
        self.q.claim('x')
        self.q.fail(job['id'], 'x', 'bad', permanent=True)
        self.assertTrue(self.q.replay_dead(job['id']))
        self.assertFalse(self.q.replay_dead(job['id']))
        with self.q._db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM events').fetchone()[0], 1)

    def test_backup_can_restore_work_and_receipts(self):
        job = self.q.enqueue('a', 'probe', {})
        self.q.claim('w')
        self.q.complete(job['id'], 'w', result={'status': 'LOCAL_OK'})
        backup = self.path.parent / 'backup.sqlite'
        self.q.backup(backup)
        restored = JobQueue(backup)
        self.assertEqual(restored.counts(), {'done': 1})
        self.assertEqual(restored.receipt(job['id'])['status'], 'LOCAL_OK')

    def test_single_host_lock_blocks_second_process(self):
        with singleton(str(self.path) + '.lock'):
            r = subprocess.run([sys.executable, '-m', 'staff.worker', '--db', str(self.path),
                                '--once', '--no-schedule'], cwd=ROOT, capture_output=True, timeout=10)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('another_worker_owns', r.stderr.decode())

    def test_killed_worker_claim_recovers_after_lease(self):
        job = self.q.enqueue('a', 'probe', {})
        program = """import sys,time
from staff.job_queue import JobQueue
q=JobQueue(sys.argv[1]);q.claim('killed',lease_seconds=0.1)
print('claimed',flush=True)
time.sleep(30)
"""
        child = subprocess.Popen([sys.executable, '-c', program, str(self.path)],
                                 cwd=ROOT, stdout=subprocess.PIPE, text=True)
        self.assertEqual(child.stdout.readline().strip(), 'claimed')
        child.kill()
        child.wait(timeout=5)
        child.stdout.close()
        # Deterministic recovery time; no network or publication involved.
        recovered = self.q.claim('restarted', now=time.time() + 1)
        self.assertEqual(recovered['id'], job['id'])
        self.assertEqual(recovered['attempts'], 2)


    def slow_probe_launcher(self, delay):
        original = subprocess.Popen
        def launch(command, **kwargs):
            script = ("import json,time,pathlib;time.sleep(" + str(delay) + ");"
                      "pathlib.Path(" + repr(command[-1]) + ").write_text(json.dumps({'status':'LOCAL_OK'}))")
            return original([sys.executable, '-c', script], **kwargs)
        return launch

    def test_long_running_handler_renews_lease(self):
        job = self.q.enqueue('slow', 'probe', {})
        worker = Worker(self.q, self.path.parent, lease=0.3, heartbeat=0.05, timeout=2)
        with patch('staff.worker.subprocess.Popen', side_effect=self.slow_probe_launcher(0.25)), \
                patch.object(self.q, 'heartbeat', wraps=self.q.heartbeat) as beat:
            worker.run_one()
        self.assertGreaterEqual(beat.call_count, 2)
        self.assertEqual(self.q.get(job['id'])['state'], 'done')

    def test_timeout_stops_child_and_retries(self):
        job = self.q.enqueue('slow', 'probe', {})
        worker = Worker(self.q, self.path.parent, lease=0.3, heartbeat=0.05, timeout=0.12)
        with patch('staff.worker.subprocess.Popen', side_effect=self.slow_probe_launcher(10)):
            worker.run_one()
        self.assertEqual(self.q.get(job['id'])['state'], 'queued')
        self.assertEqual(self.q.get(job['id'])['last_error'], 'handler_timeout')
        self.assertIsNone(self.q.receipt(job['id']))

    def test_lease_loss_cannot_complete_running_handler(self):
        job = self.q.enqueue('slow', 'probe', {})
        worker = Worker(self.q, self.path.parent, lease=0.3, heartbeat=0.05, timeout=2)
        with patch('staff.worker.subprocess.Popen', side_effect=self.slow_probe_launcher(10)), \
                patch.object(self.q, 'heartbeat', return_value=False):
            worker.run_one()
        self.assertNotEqual(self.q.get(job['id'])['state'], 'done')
        self.assertIsNone(self.q.receipt(job['id']))

    def test_stop_event_terminates_child_before_releasing_job(self):
        job = self.q.enqueue('slow', 'probe', {})
        stop = threading.Event()
        worker = Worker(self.q, self.path.parent, lease=0.3, heartbeat=0.05, timeout=2, stop=stop)
        timer = threading.Timer(0.1, stop.set)
        timer.start()
        try:
            with patch('staff.worker.subprocess.Popen', side_effect=self.slow_probe_launcher(10)):
                worker.run_one()
        finally:
            timer.join()
        self.assertEqual(self.q.get(job['id'])['last_error'], 'worker_stopping')
        self.assertIsNone(self.q.receipt(job['id']))

    def test_retry_after_blogger_write_reconciles_same_post(self):
        now = datetime.now(timezone.utc)
        day = now.astimezone(__import__('agent').AMSTERDAM).date().isoformat()
        payload = {'date': day, 'slot': 'morning'}
        job = self.q.enqueue('effect-crash', 'publish_slot', payload)
        self.q.claim('first', lease_seconds=1)
        state = {'post': None, 'insert': 0, 'publish': 0}

        class FakeBlogger:
            def posts(self, label=None, history=False):
                return [state['post']] if state['post'] else []

            def call(self, path='', method='GET', data=None, query=None):
                if path == '':
                    return {'url': 'https://www.nageshpolu.com/'}
                if path == '/posts' and method == 'POST':
                    state['insert'] += 1
                    state['post'] = {'id': '123', 'title': 'Exact title', 'status': 'DRAFT',
                                     'url': 'https://www.nageshpolu.com/verified'}
                elif path.endswith('/publish'):
                    state['publish'] += 1
                    state['post']['status'] = 'LIVE'
                return dict(state['post'])

        env = {k: 'test-only' for k in ('GOOGLE_CLIENT_ID', 'GOOGLE_CLIENT_SECRET',
                                       'BLOGGER_REFRESH_TOKEN', 'BLOGGER_BLOG_ID')}
        with patch.dict(os.environ, env), patch('staff.job_handler.verify_hosted_owner'), \
                patch('staff.job_handler.publisher_guard.install'), \
                patch('agent.Blogger', FakeBlogger), \
                patch('agent.target_time', return_value=now - __import__('datetime').timedelta(days=1)), \
                patch('agent.make_article', return_value=({'title': 'Exact title'}, {})), \
                patch('agent.render', return_value='Exact title'), \
                patch('agent.http', return_value=b'Exact title'), \
                tempfile.TemporaryDirectory() as report_dir, \
                patch('agent.REPORT', Path(report_dir)):
            first = handle('publish_slot', payload, self.q, job['id'], 'first')
            self.assertEqual(first['post_id'], '123')
            # Simulate process loss after remote success but before queue completion.
            self.q.claim('second', now=time.time() + 2)
            second = handle('publish_slot', payload, self.q, job['id'], 'second')
            self.q.complete(job['id'], 'second', result=second)
        self.assertEqual(state['insert'], 1)
        self.assertEqual(state['publish'], 1)
        self.assertEqual(self.q.receipt(job['id'])['post_id'], '123')


if __name__ == '__main__':
    unittest.main()

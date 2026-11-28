"""Single-host SQLite job state. The database must live on a persistent disk."""
import json
import sqlite3
import time
from contextlib import contextmanager


class JobQueue:
    def __init__(self, path):
        self.path = str(path)
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY, job_key TEXT UNIQUE NOT NULL,
                kind TEXT NOT NULL, payload TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'queued',
                attempts INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 4,
                next_at REAL NOT NULL, lease_until REAL,
                worker TEXT, last_error TEXT, updated_at REAL NOT NULL
            )""")
            db.execute('CREATE INDEX IF NOT EXISTS jobs_ready ON jobs(state,next_at,lease_until)')
            db.execute("""CREATE TABLE IF NOT EXISTS receipts (
                job_id INTEGER PRIMARY KEY REFERENCES jobs(id),
                result TEXT NOT NULL, completed_at REAL NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL,
                action TEXT NOT NULL, occurred_at REAL NOT NULL
            )""")

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA busy_timeout=20000')
        db.execute('PRAGMA synchronous=FULL')
        try:
            yield db
        except BaseException:
            if db.in_transaction:
                db.rollback()
            raise
        finally:
            db.close()

    def enqueue(self, key, kind, payload, *, max_attempts=4, now=None):
        if not key or not kind or max_attempts < 1:
            raise ValueError('Invalid job')
        now = time.time() if now is None else now
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute("""INSERT OR IGNORE INTO jobs
                (job_key,kind,payload,max_attempts,next_at,updated_at)
                VALUES (?,?,?,?,?,?)""",
                (key, kind, json.dumps(payload), max_attempts, now, now))
            row = db.execute('SELECT * FROM jobs WHERE job_key=?', (key,)).fetchone()
            db.commit()
            return dict(row)

    def claim(self, worker, *, lease_seconds=300, now=None):
        if not worker or lease_seconds <= 0:
            raise ValueError('Invalid lease')
        now = time.time() if now is None else now
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            # Retire exhausted leases without hiding other runnable jobs.
            db.execute("""UPDATE jobs SET state='dead',worker=NULL,lease_until=NULL,
                last_error='lease_retry_limit',updated_at=?
                WHERE state='running' AND lease_until<=? AND attempts>=max_attempts""",
                (now, now))
            row = db.execute("""SELECT * FROM jobs WHERE attempts<max_attempts AND
                ((state='queued' AND next_at<=?) OR (state='running' AND lease_until<=?))
                ORDER BY next_at,id LIMIT 1""", (now, now)).fetchone()
            if row is None:
                db.commit()
                return None
            db.execute("""UPDATE jobs SET state='running',attempts=attempts+1,
                worker=?,lease_until=?,updated_at=? WHERE id=?""",
                (worker, now + lease_seconds, now, row['id']))
            result = dict(db.execute('SELECT * FROM jobs WHERE id=?', (row['id'],)).fetchone())
            db.commit()
            return result

    def heartbeat(self, job_id, worker, *, lease_seconds=300, now=None):
        if lease_seconds <= 0:
            raise ValueError('Invalid lease')
        now = time.time() if now is None else now
        with self._db() as db:
            cur = db.execute("""UPDATE jobs SET lease_until=?,updated_at=?
                WHERE id=? AND worker=? AND state='running' AND lease_until>?""",
                (now + lease_seconds, now, job_id, worker, now))
            return cur.rowcount == 1

    def complete(self, job_id, worker, *, result=None, now=None):
        now = time.time() if now is None else now
        encoded = json.dumps(result or {})
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            cur = db.execute("""UPDATE jobs SET state='done',lease_until=NULL,
                updated_at=? WHERE id=? AND worker=? AND state='running'
                AND lease_until>?""", (now, job_id, worker, now))
            if cur.rowcount:
                db.execute('INSERT OR REPLACE INTO receipts VALUES (?,?,?)',
                           (job_id, encoded, now))
            db.commit()
            return cur.rowcount == 1

    def fail(self, job_id, worker, error, *, permanent=False, now=None):
        now = time.time() if now is None else now
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("""SELECT * FROM jobs WHERE id=? AND worker=?
                AND state='running' AND lease_until>?""", (job_id, worker, now)).fetchone()
            if row is None:
                db.commit()
                return False
            dead = permanent or row['attempts'] >= row['max_attempts']
            delay = min(3600, 30 * 2 ** min(row['attempts'] - 1, 7))
            db.execute("""UPDATE jobs SET state=?,next_at=?,lease_until=NULL,
                worker=NULL,last_error=?,updated_at=? WHERE id=?""",
                ('dead' if dead else 'queued', now + delay, str(error)[:500], now, job_id))
            db.commit()
            return True

    def get(self, job_id):
        with self._db() as db:
            row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            return dict(row) if row else None

    def receipt(self, job_id):
        with self._db() as db:
            row = db.execute('SELECT result FROM receipts WHERE job_id=?', (job_id,)).fetchone()
            return json.loads(row['result']) if row else None

    def counts(self):
        with self._db() as db:
            return {r['state']: r['n'] for r in db.execute(
                'SELECT state,COUNT(*) n FROM jobs GROUP BY state')}

    def health(self, *, now=None):
        now = time.time() if now is None else now
        with self._db() as db:
            oldest = db.execute("""SELECT MIN(next_at) FROM jobs
                WHERE state='queued' AND next_at<=?""", (now,)).fetchone()[0]
            expired = db.execute("""SELECT COUNT(*) FROM jobs
                WHERE state='running' AND lease_until<=?""", (now,)).fetchone()[0]
        return {'counts': self.counts(), 'expired_leases': expired,
                'oldest_due_seconds': max(0, now - oldest) if oldest is not None else 0}

    def replay_dead(self, job_id, *, now=None):
        """Explicit operator action only; preserves the original job key and payload."""
        now = time.time() if now is None else now
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            cur = db.execute("""UPDATE jobs SET state='queued',attempts=0,next_at=?,
                worker=NULL,lease_until=NULL,updated_at=? WHERE id=? AND state='dead'""",
                (now, now, job_id))
            if cur.rowcount:
                db.execute('INSERT INTO events(job_id,action,occurred_at) VALUES (?,?,?)',
                           (job_id, 'operator_replay', now))
            db.commit()
            return cur.rowcount == 1

    def backup(self, destination):
        with self._db() as source, sqlite3.connect(str(destination)) as target:
            source.backup(target)
            if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise RuntimeError('Backup integrity check failed')

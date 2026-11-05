"""Durable SQLite job state for a single-host autonomous staff worker.

This is a reusable primitive, not a running hosted service. Use a persistent
volume; never store this database in ephemeral GitHub Actions storage.
"""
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
            db.execute("CREATE INDEX IF NOT EXISTS jobs_ready ON jobs(state,next_at,lease_until)")

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=20000")
        try:
            yield db
        finally:
            db.close()

    def enqueue(self, key, kind, payload, *, max_attempts=4, now=None):
        if not key or not kind or max_attempts < 1:
            raise ValueError("Invalid job")
        now = time.time() if now is None else now
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""INSERT OR IGNORE INTO jobs
                (job_key,kind,payload,max_attempts,next_at,updated_at)
                VALUES (?,?,?,?,?,?)""",
                (key, kind, json.dumps(payload), max_attempts, now, now))
            row = db.execute("SELECT * FROM jobs WHERE job_key=?", (key,)).fetchone()
            db.commit()
            return dict(row)

    def claim(self, worker, *, lease_seconds=300, now=None):
        if not worker or lease_seconds <= 0:
            raise ValueError("Invalid lease")
        now = time.time() if now is None else now
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT * FROM jobs WHERE
                (state='queued' AND next_at<=?)
                OR (state='running' AND lease_until<=?)
                ORDER BY next_at,id LIMIT 1""", (now, now)).fetchone()
            if row is None:
                db.commit()
                return None
            if row["attempts"] >= row["max_attempts"]:
                db.execute("UPDATE jobs SET state='dead',updated_at=? WHERE id=?",
                           (now,row["id"]))
                db.commit()
                return None
            db.execute("""UPDATE jobs SET state='running',attempts=attempts+1,
                worker=?,lease_until=?,updated_at=? WHERE id=?""",
                (worker,now+lease_seconds,now,row["id"]))
            result = dict(db.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone())
            db.commit()
            return result

    def heartbeat(self, job_id, worker, *, lease_seconds=300, now=None):
        now = time.time() if now is None else now
        with self._db() as db:
            cur = db.execute("""UPDATE jobs SET lease_until=?,updated_at=?
                WHERE id=? AND worker=? AND state='running' AND lease_until>?""",
                (now+lease_seconds,now,job_id,worker,now))
            return cur.rowcount == 1

    def complete(self, job_id, worker, *, now=None):
        now = time.time() if now is None else now
        with self._db() as db:
            cur = db.execute("""UPDATE jobs SET state='done',lease_until=NULL,
                updated_at=? WHERE id=? AND worker=? AND state='running'
                AND lease_until>?""", (now,job_id,worker,now))
            return cur.rowcount == 1

    def fail(self, job_id, worker, error, *, now=None):
        now = time.time() if now is None else now
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT * FROM jobs WHERE id=? AND worker=?
                AND state='running' AND lease_until>?""",
                (job_id,worker,now)).fetchone()
            if row is None:
                db.commit()
                return False
            dead = row["attempts"] >= row["max_attempts"]
            delay = min(3600, 30 * 2 ** min(row["attempts"]-1, 7))
            db.execute("""UPDATE jobs SET state=?,next_at=?,lease_until=NULL,
                worker=NULL,last_error=?,updated_at=? WHERE id=?""",
                ("dead" if dead else "queued",now+delay,str(error)[:500],now,job_id))
            db.commit()
            return True

    def counts(self):
        with self._db() as db:
            return {row["state"]:row["n"] for row in db.execute(
                "SELECT state,COUNT(*) n FROM jobs GROUP BY state")}

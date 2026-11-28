"""Local operator inspection, explicit dead-letter replay, and SQLite backup."""
import argparse
import json
import sys
import time
from pathlib import Path
from staff.job_queue import JobQueue


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--db', required=True)
    p.add_argument('action', choices=('health', 'dead', 'replay', 'backup'))
    p.add_argument('--job-id', type=int)
    p.add_argument('--out')
    p.add_argument('--max-age', type=int, default=120)
    args = p.parse_args()
    db = Path(args.db).resolve()
    if not db.is_file():
        p.error('Existing database required; inspection must not create an empty queue')
    q = JobQueue(db)
    if args.action == 'health':
        path = db.parent / 'health.json'
        try:
            health = json.loads(path.read_text())
            fresh = 0 <= time.time() - health['updated_at'] <= args.max_age
            healthy = fresh and health['status'] == 'running' and health['oldest_due_seconds'] < 900
            print(json.dumps({**health, 'heartbeat_fresh': fresh, 'healthy': healthy}))
            return 0 if healthy else 1
        except (OSError, ValueError, KeyError):
            print(json.dumps({'healthy': False, 'reason': 'health_evidence_unavailable'}))
            return 1
    if args.action == 'dead':
        with q._db() as con:
            rows = [dict(r) for r in con.execute("""SELECT id,job_key,attempts,last_error,updated_at
                       FROM jobs WHERE state='dead' ORDER BY id DESC LIMIT 100""")]
        print(json.dumps(rows, indent=2))
    elif args.action == 'replay':
        if not args.job_id:
            p.error('--job-id is required for explicit replay')
        if not q.replay_dead(args.job_id):
            p.error('Job is missing or not in dead-letter state')
        print(json.dumps({'requeued_job_id': args.job_id}))
    elif args.action == 'backup':
        if not args.out or Path(args.out).resolve() == db or Path(args.out).exists():
            p.error('--out must identify a new file, distinct from the live database')
        q.backup(args.out)
        print(json.dumps({'backup_created': True}))
    return 0


if __name__ == '__main__':
    sys.exit(main())

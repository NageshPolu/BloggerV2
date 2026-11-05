"""Tests for durable job state and guarded recovery semantics."""
import tempfile
import unittest
from pathlib import Path
from staff.job_queue import JobQueue


class JobQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "jobs.sqlite"
        self.q = JobQueue(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_deduplicates_across_restarts(self):
        first = self.q.enqueue("2026-11-05:evening", "publish", {"slot":"evening"}, now=100)
        second = JobQueue(self.path).enqueue("2026-11-05:evening","publish",{"slot":"changed"},now=101)
        self.assertEqual(first["id"],second["id"])
        self.assertEqual(second["payload"], '{"slot": "evening"}')

    def test_lease_and_expiry(self):
        self.q.enqueue("a","research",{},now=100)
        claimed=self.q.claim("worker1",now=100,lease_seconds=10)
        self.assertIsNone(self.q.claim("worker2",now=105))
        self.assertFalse(self.q.complete(claimed["id"],"worker1",now=111))
        recovered=self.q.claim("worker2",now=111)
        self.assertEqual(recovered["attempts"],2)
        self.assertTrue(self.q.complete(claimed["id"],"worker2",now=112))
        self.assertIsNone(self.q.claim("worker3",now=113))

    def test_retry_backoff_dead_letter(self):
        self.q.enqueue("a","research",{},max_attempts=2,now=100)
        one=self.q.claim("worker",now=100)
        self.assertTrue(self.q.fail(one["id"],"worker","timeout",now=101))
        self.assertIsNone(self.q.claim("worker",now=120))
        two=self.q.claim("worker",now=131)
        self.assertEqual(two["attempts"],2)
        self.assertTrue(self.q.fail(two["id"],"worker","timeout",now=132))
        self.assertEqual(self.q.counts()["dead"],1)

    def test_heartbeat_requires_valid_owner(self):
        self.q.enqueue("a","research",{},now=100)
        job=self.q.claim("worker",now=100,lease_seconds=10)
        self.assertFalse(self.q.heartbeat(job["id"],"intruder",now=101))
        self.assertTrue(self.q.heartbeat(job["id"],"worker",now=105,lease_seconds=20))
        self.assertTrue(self.q.complete(job["id"],"worker",now=120))


if __name__ == "__main__":
    unittest.main()

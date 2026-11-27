"""Unattended Blogger escalation: duplicate safety and verified resolution."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from staff import blogger_sla_incident as incident


class BloggerIncidentTests(unittest.TestCase):
    def test_overnight_incident_belongs_to_original_calendar_day(self):
        self.assertEqual(
            incident.incident_date(datetime(2026, 11, 25, 6, 0, tzinfo=timezone.utc)),
            "2026-11-24")
        self.assertEqual(
            incident.incident_date(datetime(2026, 11, 25, 6, 15, tzinfo=timezone.utc)),
            "2026-11-25")

    def test_failed_recovery_opens_one_issue_not_spam(self):
        now = datetime(2026, 11, 25, 17, 30, tzinfo=timezone.utc)
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "NageshPolu/BloggerV2",
                                          "GITHUB_RUN_ID": "12345"}):
            with mock.patch.object(incident, "find_issue", return_value=None):
                with mock.patch.object(incident, "api_request", return_value={
                        "html_url": "https://github.com/NageshPolu/BloggerV2/issues/123"}) as request:
                    incident.open_incident(now)
                    self.assertEqual(request.call_count, 1)
                    self.assertEqual(request.call_args.args[1], "POST")
                    payload = request.call_args.args[2]
                    self.assertEqual(payload["title"], incident.PREFIX + "2026-11-25")
                    self.assertIn("@NageshPolu", payload["body"])
                    self.assertIn("/actions/runs/12345", payload["body"])
            with mock.patch.object(incident, "find_issue", return_value={
                    "number": 123, "state": "open", "html_url": "https://github.com/example/issues/123"}):
                with mock.patch.object(incident, "api_request") as request:
                    incident.open_incident(now)
                    request.assert_not_called()

    def test_unverified_or_missing_evening_never_closes_incident(self):
        now = datetime(2026, 11, 25, 17, 30, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as dirname:
            with mock.patch.object(incident, "REPORT", Path(dirname)):
                with mock.patch("watchdog.due_checks", return_value=[
                    ("morning", "2026-11-25"), ("evening", "2026-11-25")]):
                    morning = {"status": "COMPLETE", "slot": "morning",
                               "label": "v2-2026-11-25-morning", "post_id": "1",
                               "url": "https://www.nageshpolu.com/morning"}
                    (Path(dirname) / "watchdog-2026-11-25-morning.json").write_text(json.dumps(morning))
                    with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "NageshPolu/BloggerV2"}):
                        with mock.patch.object(incident, "find_issue", side_effect=[
                                {"number": 123, "state": "open"}, None]) as search:
                            with mock.patch.object(incident, "api_request") as request:
                                incident.resolve_incident(now)
                                self.assertEqual(search.call_count, 2)
                                request.assert_not_called()

    def test_both_exact_live_reports_can_resolve_existing_incident(self):
        now = datetime(2026, 11, 25, 17, 30, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as dirname:
            with mock.patch.object(incident, "REPORT", Path(dirname)):
                with mock.patch("watchdog.due_checks", return_value=[
                    ("morning", "2026-11-25"), ("evening", "2026-11-25")]):
                    for slot, post_id in (("morning", "1"), ("evening", "2")):
                        row = {"status": "COMPLETE", "slot": slot,
                               "label": "v2-2026-11-25-" + slot,
                               "post_id": post_id,
                               "url": "https://www.nageshpolu.com/" + slot}
                        (Path(dirname) / ("watchdog-2026-11-25-" + slot + ".json")).write_text(json.dumps(row))
                    with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "NageshPolu/BloggerV2"}):
                        with mock.patch.object(incident, "find_issue", side_effect=[
                                {"number": 123, "state": "open"}, None]) as search:
                            with mock.patch.object(incident, "api_request", return_value={
                                    "html_url": "https://github.com/NageshPolu/BloggerV2/issues/123"}) as request:
                                incident.resolve_incident(now)
                                self.assertEqual(search.call_count, 2)
                                self.assertEqual(request.call_count, 2)
                                self.assertEqual(request.call_args.args[1], "PATCH")
                                self.assertEqual(request.call_args.args[2], {"state": "closed"})

    def test_recovered_yesterday_closes_historical_incident_after_morning_deadline(self):
        now = datetime(2026, 11, 25, 17, 30, tzinfo=timezone.utc)
        verified = [
            {"status": "COMPLETE", "slot": slot, "post_id": post_id,
             "url": "https://www.nageshpolu.com/" + slot,
             "label": "v2-2026-11-24-" + slot}
            for slot, post_id in (("morning", "1"), ("evening", "2"))
        ]
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "NageshPolu/BloggerV2"}):
            with mock.patch.object(incident, "find_issue", side_effect=[
                    None, {"number": 96, "state": "open"}]):
                with mock.patch.object(incident, "verify_prior_day", return_value=verified) as verify:
                    with mock.patch.object(incident, "api_request", return_value={
                            "html_url": "https://github.com/NageshPolu/BloggerV2/issues/96"}) as request:
                        incident.resolve_incident(now)
                        verify.assert_called_once_with(now, "2026-11-24")
                        self.assertEqual(request.call_count, 2)
                        self.assertEqual(request.call_args.args[2], {"state": "closed"})

    def test_unverified_yesterday_remains_open_no_matter_what(self):
        now = datetime(2026, 11, 25, 17, 30, tzinfo=timezone.utc)
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "NageshPolu/BloggerV2"}):
            with mock.patch.object(incident, "find_issue", side_effect=[
                    None, {"number": 96, "state": "open"}]):
                with mock.patch.object(incident, "verify_prior_day",
                                       side_effect=RuntimeError("HTTP 429 public unverified")):
                    with mock.patch.object(incident, "api_request") as request:
                        incident.resolve_incident(now)
                        request.assert_not_called()

    def test_ci_and_real_publication_have_different_queues(self):
        root = Path(__file__).resolve().parents[1]
        publisher = (root / ".github/workflows/agent.yml").read_text()
        self.assertIn("github.event_name == 'pull_request'", publisher)
        self.assertIn("'content-agent-v3-ci'", publisher)
        self.assertIn("'content-agent-v3-publisher'", publisher)
        recovery = (root / ".github/workflows/auto-recovery.yml").read_text()
        self.assertIn("python staff/blogger_sla_incident.py open", recovery)
        self.assertIn("python staff/blogger_sla_incident.py resolve", recovery)
        self.assertIn("issues: write", recovery)
        self.assertIn("python watchdog.py", recovery)


if __name__ == "__main__":
    unittest.main()


class ScriptEntrypointImportTests(unittest.TestCase):
    def test_script_run_by_path_can_import_root_watchdog(self):
        import subprocess, sys, pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        code = ("import runpy,sys;sys.path[0]=str(sys.argv[1]);"
                "m=runpy.run_path('staff/blogger_sla_incident.py',run_name='x');"
                "import watchdog;print('ok')")
        r = subprocess.run([sys.executable, "-c", code, str(root / "staff")],
                           cwd=root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

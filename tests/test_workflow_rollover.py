"""Guard against false-green autonomous publication after midnight rollover."""
import unittest
from pathlib import Path


class PublisherWorkflowRolloverTests(unittest.TestCase):
    def setUp(self):
        self.workflow = (Path(__file__).resolve().parents[1] /
                         '.github/workflows/agent.yml').read_text(encoding='utf-8')

    def test_early_scheduled_runs_target_local_morning_and_evening(self):
        # These provide native Blogger scheduled publication before the
        # deadlines, rather than relying only on GitHub at 07:00/17:00.
        self.assertIn("17 2,3 * * *", self.workflow)
        self.assertIn("17 12,13 * * *", self.workflow)
        self.assertIn("RUN_SLOT=morning", self.workflow)
        self.assertIn("RUN_SLOT=evening", self.workflow)
        self.assertIn("Preparing Blogger's native 07:00 Amsterdam schedule.", self.workflow)
        self.assertIn("Preparing Blogger's native 17:00 Amsterdam schedule.", self.workflow)
        agent_path = (Path(__file__).resolve().parents[1] / 'agent.py')
        agent_text = agent_path.read_text(encoding='utf-8')
        self.assertIn("'publishDate': target.isoformat()", agent_text)
        self.assertIn("if current.get('status') == 'SCHEDULED'", agent_text)
        self.assertIn("return {'status': 'SCHEDULED'", agent_text)

    def test_delayed_evening_cron_uses_guarded_previous_day_date(self):
        self.assertIn('github.event.schedule', self.workflow)
        self.assertIn('CATCHUP_DATE=$(TZ=Europe/Amsterdam date -d yesterday +%F)', self.workflow)
        self.assertIn('args+=(--catchup-date "$CATCHUP_DATE")', self.workflow)

    def test_overnight_recovery_rechecks_both_original_due_slots(self):
        recovery = (Path(__file__).resolve().parents[1] /
                    '.github/workflows/auto-recovery.yml').read_text(encoding='utf-8')
        self.assertIn('python publisher_guard.py --mode run --slot evening --catchup-date "$previous_date"', recovery)
        self.assertIn('python watchdog.py', recovery)
        self.assertLess(recovery.index('python publisher_guard.py --mode run --slot evening'),
                        recovery.index('python watchdog.py'))

    def test_independent_intake_completion_verifies_due_blogger_slots(self):
        root = Path(__file__).resolve().parents[1]
        watchdog = (root / '.github/workflows/watchdog.yml').read_text(encoding='utf-8')
        recovery = (root / '.github/workflows/auto-recovery.yml').read_text(encoding='utf-8')
        self.assertIn('"BloggerV2 Continuous Reviewed Article Intake"', watchdog)
        self.assertIn("github.event.workflow_run.event == 'schedule'", watchdog)
        self.assertIn("github.event.workflow_run.head_branch == 'main'", watchdog)
        self.assertIn('python watchdog.py', watchdog)
        self.assertIn("github.event.workflow_run.event == 'workflow_run'", recovery)
        self.assertIn('python staff/watchdog_failure_gate.py', recovery)
        self.assertIn('python publisher_guard.py --mode run --slot "$slot"', recovery)
        self.assertNotIn('python publisher_guard.py --mode run --slot auto', recovery)
        self.assertIn('MISSING_SLOTS: ${{ steps.missing.outputs.missing_slots }}', recovery)
        # All triggered recovery runs keep the existing shared publisher lock.
        self.assertIn('group: content-agent-v3-publisher', recovery)
        self.assertNotIn('BloggerV2 Automatic SLA Recovery"', watchdog)

    def test_amsterdam_date_is_frozen_before_retry_loop(self):
        self.assertIn('start_local_date=$(TZ=Europe/Amsterdam date +%F)', self.workflow)
        self.assertIn('current_local_date=$(TZ=Europe/Amsterdam date +%F)', self.workflow)
        self.assertLess(
            self.workflow.index('start_local_date=$(TZ=Europe/Amsterdam date +%F)'),
            self.workflow.index('for attempt in $(seq 1 "$max_attempts"); do'))

    def test_cross_midnight_retries_fail_before_agent_can_return_empty_success(self):
        condition = ('if [[ "$RUN_MODE" == "run" && "$RUN_SLOT" == "auto" && '
                     '"$current_local_date" != "$start_local_date" ]]; then')
        self.assertIn(condition, self.workflow)
        guard = self.workflow[self.workflow.index(condition):]
        self.assertIn('exit 1', guard[:350])
        self.assertLess(self.workflow.index(condition),
                        self.workflow.index('python publisher_guard.py "${args[@]}" || rc=$?'))


if __name__ == '__main__':
    unittest.main()

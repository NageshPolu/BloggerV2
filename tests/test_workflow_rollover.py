"""Guard against false-green autonomous publication after midnight rollover."""
import unittest
from pathlib import Path


class PublisherWorkflowRolloverTests(unittest.TestCase):
    def setUp(self):
        self.workflow = (Path(__file__).resolve().parents[1] /
                         '.github/workflows/agent.yml').read_text(encoding='utf-8')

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
                        self.workflow.index('if python publisher_guard.py "${args[@]}"; then'))


if __name__ == '__main__':
    unittest.main()

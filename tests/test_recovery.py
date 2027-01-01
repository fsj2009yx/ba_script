import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from core.common import FocusLost, ScreenTimeout
from core.recovery import recover_home
from tasks.runner import run_steps
from tests.settings import RECOVERY


class RunnerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ui = Mock(fallbacks=0, ocr_failures=0, recovery=RECOVERY)
        self.ui.client.last = None
        self.ui.wait.return_value = ("home", Mock())
        self.args = Mock(log_dir=Path(temp.name), ap_strategy="2")

    def run_tasks(self, *steps):
        with self.assertLogs("BA"):
            return run_steps(self.ui, self.args, "test", [(k, k, task) for k, task in steps])

    def test_block_defense_and_continue_missions(self):
        error = Mock(side_effect=ScreenTimeout("ocr"))
        defense, daily = Mock(return_value=None), Mock(return_value=None)
        self.assertEqual(self.run_tasks(("event", error), ("defense", defense), ("daily", daily)), 1)
        self.assertEqual(error.call_count, RECOVERY.task_retries + 1)
        defense.assert_not_called()
        daily.assert_called_once()

    def test_injected_recovery_controls_retries_and_continuation(self):
        self.ui.recovery = replace(RECOVERY, task_retries=0, continue_on_failure=False, loading_timeout=7)
        failed = Mock(side_effect=ScreenTimeout("ocr"))
        daily = Mock()
        self.assertEqual(self.run_tasks(("event", failed), ("daily", daily)), 1)
        failed.assert_called_once()
        daily.assert_not_called()
        self.assertEqual(self.ui.wait.call_args.kwargs["timeout"], 7)

    def test_recover_then_succeed(self):
        action = Mock(side_effect=[ScreenTimeout("ocr"), None])
        self.ui.wait.side_effect = [("mail", Mock()), ("home", Mock())]
        self.assertEqual(self.run_tasks(("mail", action)), 0)
        self.ui.key.assert_called_once()
        self.assertEqual(self.ui.key.call_args.args[2], "Esc")

    def test_focus_loss_never_triggers_input(self):
        with self.assertRaises(FocusLost):
            self.run_tasks(("mail", Mock(side_effect=FocusLost())))
        self.ui.key.assert_not_called()
        self.ui.wait.assert_not_called()

    def test_pending_sweep_never_retried(self):
        def submit(ui, args):
            ui.journal.start(100, {12: 2}, {})
            ui.journal.prepare(12, 2, 40, 100)
            raise ScreenTimeout("network")

        task = Mock(side_effect=submit)
        self.assertEqual(self.run_tasks(("event", task)), 1)
        self.assertEqual(self.run_tasks(("event", task)), 1)
        task.assert_called_once()

    def test_unknown_page_never_pressed(self):
        self.ui.wait.side_effect = ScreenTimeout("unknown")
        with self.assertRaises(ScreenTimeout):
            recover_home(self.ui)
        self.ui.key.assert_not_called()

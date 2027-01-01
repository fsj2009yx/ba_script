import itertools
import unittest
from unittest.mock import Mock, patch

from core.common import Stop
from services.rewards import read_pyroxene
from tasks.missions import PROGRESS_BOX, claim_milestone
from tasks.runner import run_steps
from tests.settings import RECOVERY


class MilestoneTests(unittest.TestCase):
    def setUp(self):
        self.ui = Mock(inflight=False, fallbacks=0, ocr_failures=0, recovery=RECOVERY)
        self.ui.client.active_time.side_effect = itertools.count()
        self.ui.client.last = None
        self.ui.wait.return_value = ("daily", Mock())
        self.ui.has.return_value = False
        self.progress = "8/8"
        self.label = "领取"
        self.ui.read.side_effect = lambda _, box: self.progress if box == PROGRESS_BOX else self.label
        self.ui.route.side_effect = self.claim
        self.yellow = self.enterContext(patch("tasks.missions.yellow_button", return_value=True))

    def claim(self, *args, **kwargs):
        self.label = "完成"
        self.yellow.return_value = False

    def test_balance_formats(self):
        for raw, expected in (
            ("0", 0),
            ("12345", 12345),
            ("1,234,567", 1234567),
            ("22，829", 22829),
            ("", None),
            ("2,1", None),
            ("O20", None),
            ("-20", None),
            ("20/20", None),
        ):
            self.ui.numeric_text.return_value = raw
            self.assertEqual(read_pyroxene(self.ui, Mock()), expected)

    def test_refresh_and_balance_lag(self):
        self.yellow.side_effect = [False, True, True, True]
        self.ui.numeric_text.side_effect = ["995", "999", "999", "999", "", "1,019", "1,019"]
        with self.assertLogs("BA") as logs:
            self.assertEqual(claim_milestone(self.ui), ("8/8", "完成"))
        self.assertIn("999 → 1019（+20）", logs.output[-1])
        self.ui.route.assert_called_once_with("missions.milestone", fallback=False)
        self.assertFalse(self.ui.inflight)

    def test_completed_before_entry(self):
        self.label = "完成"
        self.assertEqual(claim_milestone(self.ui), ("8/8", "完成"))
        self.ui.route.assert_not_called()
        self.ui.numeric_text.assert_not_called()

    def test_incomplete(self):
        self.progress = "7/8"
        self.label = ""
        self.yellow.return_value = False
        self.assertEqual(claim_milestone(self.ui)[0], "7/8")
        self.ui.route.assert_not_called()

    def test_no_stable_baseline_no_click(self):
        self.ui.numeric_text.side_effect = itertools.cycle(["", "22,829", "22,849"])
        with self.assertRaisesRegex(Stop, "未点击"):
            claim_milestone(self.ui)
        self.ui.route.assert_not_called()

    def test_balance_alone_is_not_confirmation(self):
        self.ui.route.side_effect = None
        self.ui.numeric_text.side_effect = itertools.chain(["100", "100"], itertools.repeat("120"))
        with self.assertRaisesRegex(Stop, "未能核验"):
            claim_milestone(self.ui)
        self.ui.route.assert_called_once()
        self.assertTrue(self.ui.inflight)

    def test_single_correct_frame_is_not_confirmation(self):
        self.ui.numeric_text.side_effect = itertools.chain(["100", "100", "120"], itertools.repeat("100"))
        with self.assertRaisesRegex(Stop, "未能核验"):
            claim_milestone(self.ui)
        self.ui.route.assert_called_once()

    def test_no_task_retry_after_uncertain_claim(self):
        self.ui.numeric_text.side_effect = itertools.chain(["100", "100"], itertools.repeat("140"))
        action = Mock(side_effect=lambda ui, args: claim_milestone(ui))
        with patch("tasks.runner.recover_home"), self.assertLogs("BA") as logs:
            code = run_steps(self.ui, Mock(ap_strategy="2"), "test", [("daily", "工作任务", action)])
        self.assertEqual(code, 1)
        self.assertIn("最后读到 140", " ".join(logs.output))
        action.assert_called_once()
        self.ui.route.assert_called_once()

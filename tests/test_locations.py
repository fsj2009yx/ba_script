import unittest
from unittest.mock import Mock, patch

from core.common import Stop
from core.config import Defaults
from tasks.bounty import bounty


class LocationTests(unittest.TestCase):
    def setUp(self):
        self.ui = Mock()
        self.frame = Mock()
        self.ui.wait.return_value = ("bounty", self.frame)
        self.ui.remaining.return_value = 1

    def test_bounty_area_must_match_label_before_click(self):
        self.ui.read.return_value = "街道"
        with self.assertRaisesRegex(Stop, "宅邸"):
            bounty(self.ui, Defaults(bounty_area=5))
        self.ui.read.assert_called_once_with(self.frame, (1152, 651, 1227, 691))
        self.ui.press.assert_not_called()
        self.ui.journal.start.assert_not_called()

    def test_bounty_area_and_highest_stage_reach_journal(self):
        self.ui.read.return_value = "讲堂"
        self.ui.remaining.return_value = 3
        self.ui.ratio.return_value = (0, 6)
        with (
            patch("tasks.bounty.highest_starred", return_value=(9, (1124, 400))) as highest,
            patch("tasks.bounty.wait_stage") as verify,
            patch("tasks.bounty.wait_sweep_amount"),
            patch("tasks.bounty.confirm_sweep") as submit,
        ):
            bounty(self.ui, Defaults(bounty_area=3), return_to_campaign=True)
        self.ui.scroll.assert_any_call(self.frame, "bounty", (907, 400), 18)
        self.ui.press.assert_any_call(self.frame, "bounty", (907, 439))
        highest.assert_called_once_with(self.ui, self.frame, "bounty_list")
        verify.assert_called_once_with(self.ui, "bounty_detail", 9)
        self.ui.journal.start.assert_called_once_with(3, {9: 3}, {"area": 3, "stage": 9})
        submit.assert_called_once()
        self.ui.journal.settle.assert_called_once_with(0)
        self.ui.back_to_campaign.assert_called_once_with("bounty_list")

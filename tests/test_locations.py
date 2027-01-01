import unittest
from unittest.mock import Mock, call, patch

import numpy as np

from core.common import Stop
from core.config import Defaults
from tasks.bounty import bounty
from tasks.schedule import schedule


def title(name, y, score=0.99):
    # OCR 坐标相对名称列的上边缘。
    return ([(10, y - 145), (120, y - 125)], name, score)


class LocationTests(unittest.TestCase):
    def setUp(self):
        self.ui = Mock()
        self.frame = Mock(pixels=np.full((720, 1280, 3), 255, np.uint8))
        self.ui.wait.return_value = ("schedule", self.frame)
        self.ui.travel.return_value = self.frame
        self.ui.remaining.return_value = 1
        self.ui.ratio.return_value = (0, 7)
        self.ui.inflight = False
        self.enterContext(patch("tasks.schedule.SCHEDULE_ROOMS", ((292, 214),)))
        self.room = self.enterContext(patch("tasks.schedule.open_schedule_room"))

    def test_only_configured_locations_until_tickets_run_out(self):
        self.ui.ocr.return_value = ([title("夏莱生活区", 267), title("阿拜多斯高等学院", 479)], None)
        self.room.side_effect = [None, self.frame]
        schedule(self.ui, Defaults(schedule_locations=(4, 2, 1)))
        self.assertEqual(self.ui.press.call_args_list, [
            call(self.frame, "schedule", (890, 503)), call(self.frame, "schedule", (890, 291)),
        ])
        self.ui.accept.assert_called_once()
        self.assertFalse(self.ui.inflight)
        self.ui.lobby.assert_called_once_with("schedule")

    def test_no_spill_to_unlisted_locations(self):
        self.ui.ocr.return_value = ([title("夏莱生活区", 267)], None)
        self.room.return_value = None
        reason = schedule(self.ui, Defaults(schedule_locations=(2,)))
        self.assertIn("保留 1 张", reason)
        self.ui.press.assert_called_once()
        self.ui.accept.assert_not_called()

    def test_scrolled_locations_use_current_title_positions(self):
        bottom = [title("狂猎综合艺术区", 596)]
        middle = [title("圣三一广场区", 380)]
        self.ui.ocr.side_effect = [(bottom, None), (bottom, None), (middle, None)]
        self.room.side_effect = [None, self.frame]
        schedule(self.ui, Defaults(schedule_locations=(12, 6)))
        self.assertEqual([c.args[-1] for c in self.ui.scroll.call_args_list], [-18, -18, 3])
        self.assertEqual([c.args[-1] for c in self.ui.press.call_args_list], [(890, 620), (890, 404)])
        self.ui.accept.assert_called_once()

    def test_missing_or_uncertain_location_never_clicks_other_cards(self):
        self.ui.ocr.return_value = ([title("夏莱业务区", 161), title("夏莱生活区", 267, 0.4)], None)
        with self.assertRaisesRegex(Stop, "夏莱生活区"):
            schedule(self.ui, Defaults(schedule_locations=(2,)))
        self.ui.press.assert_not_called()
        self.ui.accept.assert_not_called()

    def test_partially_used_tickets_count_as_completed(self):
        self.ui.remaining.return_value = 2
        self.ui.ratio.return_value = (1, 7)
        self.ui.ocr.return_value = ([title("D．U． 白鸟区", 384)], None)
        with self.assertLogs("BA") as logs:
            self.assertIsNone(schedule(self.ui, Defaults(schedule_locations=(9,))))
        self.assertIn("保留 1 张", " ".join(logs.output))
        self.ui.accept.assert_called_once()

    def test_unexpected_balance_stops_before_next_location(self):
        self.ui.ocr.return_value = ([title("夏莱生活区", 267)], None)
        self.ui.ratio.return_value = (1, 7)
        with self.assertRaisesRegex(Stop, "日程券变化异常"):
            schedule(self.ui, Defaults())
        self.ui.press.assert_called_once()
        self.ui.accept.assert_called_once()
        self.assertTrue(self.ui.inflight)

    def test_zero_tickets_skip_location_selection(self):
        self.ui.remaining.return_value = 0
        for task in (schedule, bounty):
            with self.subTest(task=task):
                self.assertIn("已清零", task(self.ui, Defaults()))
                self.ui.scroll.assert_not_called()
                self.ui.press.assert_not_called()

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

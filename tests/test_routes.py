import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import numpy as np

from core.capture import Frame
from core.common import ScreenTimeout, Stop
from core.fallback import Routes
from core.navigator import UI
from services.stages import detail_number, read_event_rows, wait_stage
from tasks.event import event_detail_stars, open_event_stage
from tests.settings import RECOVERY
from tools.extract_routes import completed_runs


class NavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ui = UI(None, RECOVERY)
        with np.load(Path(__file__).parent / "fixtures" / "digits.npz") as bundle:
            cls.samples = dict(bundle)

    def frame(self, *names):
        pixels = np.zeros((720, 1280, 3), np.uint8)
        for name in names:
            a = self.ui.anchors[name]
            h, w = a.image.shape[:2]
            pixels[a.y : a.y + h, a.x : a.x + w] = a.image
        return Frame(pixels, (0, 0, 1280, 720))

    def test_real_nonzero_counters_never_match_zero(self):
        for state, sample in (("mail", "mail_nonempty"), ("arena", "arena_full")):
            name = state + "_empty"
            f = self.frame(state, name)
            self.assertTrue(self.ui.has(f, name))
            a = self.ui.anchors[name]
            h, w = a.image.shape[:2]
            f.pixels[a.y : a.y + h, a.x : a.x + w] = self.samples[sample]
            self.assertFalse(self.ui.has(f, name))

    def test_all_zero_balances_without_ocr(self):
        with patch.object(self.ui, "_engine", return_value=(None, None)), self.assertLogs("BA"):
            for state in ("mail", "schedule", "bounty", "arena"):
                f = self.frame(state, state + "_empty")
                self.assertEqual(self.ui.remaining(f, state, (0, 0, 50, 30)), 0)
                with self.assertRaises(Stop):
                    self.ui.remaining(self.frame(state), state, (0, 0, 50, 30))

    def test_real_stars_and_missing_numbers(self):
        with patch.object(self.ui, "_engine", return_value=(None, None)), self.assertLogs("BA"):
            f = self.frame("event_quests", "row_10", "row_11", "row_12")
            self.assertEqual(read_event_rows(self.ui, f), [(301, 10), (415, 11), (529, 12)])
            for n in (10, 11, 12):
                f = self.frame("event_detail", f"detail_{n}")
                self.assertEqual(detail_number(self.ui, f), n)
            f.pixels[352:447, 153:178] = self.samples["stars"]
            self.assertEqual(event_detail_stars(f), 3)
            f.pixels[385:414, 153:178] = 0
            self.assertEqual(event_detail_stars(f), 2)

    def test_bounty_detail_requires_both_titles_and_ignores_terrain(self):
        # 任务信息和关号也可能出现在活动里，单有变暗的悬赏标题也不能认作详情。
        for names in (
            ("bounty_detail", "bounty_ten", "sweep_start", "event_detail"),
            ("bounty_dimmed", "bounty_ten"),
            ("bounty", "bounty_detail"),
        ):
            with self.subTest(names=names):
                self.assertFalse(self.ui.has(self.frame(*names), "bounty_detail"))

        self.assertTrue(self.ui.has(self.frame("defense_detail"), "defense_detail"))
        for terrain in ((), ("defense_detail",)):
            with self.subTest(terrain=terrain):
                frame = self.frame("bounty_dimmed", "bounty_detail", "bounty_ten", *terrain)
                self.assertTrue(self.ui.has(frame, "bounty_detail"))
                self.assertFalse(self.ui.has(frame, "defense_detail"))
                self.assertFalse(self.ui.has(frame, "bounty"))
                with patch.object(self.ui, "client") as client:
                    client.frame.return_value = frame
                    client.active_time.side_effect = [0, 1, 6]
                    wait_stage(self.ui, "bounty_detail", 10)

    def test_stage_timeout_reports_missing_page_unreadable_or_wrong_number(self):
        for frame, number, reason in (
            (self.frame("bounty_ten"), 9, "未识别到详情页 bounty_detail"),
            (self.frame("bounty_dimmed", "bounty_detail"), Stop(), "无法确认关卡编号"),
            (self.frame("bounty_dimmed", "bounty_detail", "bounty_ten"), 10, "第 10 关"),
        ):
            with (
                self.subTest(reason=reason),
                patch.object(self.ui, "client") as client,
                patch.object(self.ui, "number", side_effect=[number]),
                patch("services.stages.time.sleep"),
                self.assertRaisesRegex(ScreenTimeout, reason),
            ):
                client.frame.return_value = frame
                client.active_time.side_effect = [0, 1, 6]
                wait_stage(self.ui, "bounty_detail", 9)

    def test_event_navigation_does_not_depend_on_strategy_weights(self):
        frame = self.frame("event_quests", "row_12")
        point = self.ui.routes.point("event.12")
        with (
            patch.object(self.ui, "wait", return_value=("event_quests", frame)),
            patch.object(self.ui, "route") as route,
            patch.object(self.ui, "press") as press,
            patch("tasks.event.wait_stage") as verify,
        ):
            open_event_stage(self.ui, 12, None, point)
            route.assert_called_once_with("event.12")
            press.assert_not_called()
            for stage, target in [(9, point), (12, (1124, 480))]:
                open_event_stage(self.ui, stage, None, target)
                press.assert_called_with(frame, "event_quests", target)
                verify.assert_called_with(self.ui, "event_detail", stage)
            route.assert_called_once()

    def test_templates_for_last_three_do_not_hide_nine(self):
        frame = self.frame("event_quests", "row_10", "row_11", "row_12")
        detected = [([(0, 50), (0, 126)], "09", 0.99)]
        with patch.object(self.ui, "ocr", return_value=(detected, None)):
            self.assertEqual(read_event_rows(self.ui, frame, requested=9), [(187, 9)])

    def test_find_stage_across_pages_uses_new_frame_and_verifies_number(self):
        ui = Mock(anchors={})
        first, second = self.frame(), self.frame()
        ui.wait.side_effect = [("event_quests", f) for f in (first, first, second)]
        with (
            patch("services.stages.read_event_rows", side_effect=[[(300, 12)], [(410, 7)]]),
            patch("tasks.event.wait_stage") as verify,
        ):
            open_event_stage(ui, 7, 12, (1124, 300))
        ui.travel.assert_called_once()
        self.assertEqual([c.args[-1] for c in ui.scroll.call_args_list], [-18, 3])
        self.assertIs(ui.press.call_args.args[0], second)
        self.assertEqual(ui.press.call_args.args[2], (1124, 410))
        verify.assert_called_once_with(ui, "event_detail", 7)

    def test_unavailable_weighted_stage_stops_at_top(self):
        ui = Mock()
        ui.wait.return_value = ("event_quests", self.frame())
        with (
            patch("services.stages.read_event_rows", return_value=[(300, 10)]),
            self.assertRaisesRegex(Stop, "第 09 关"),
        ):
            open_event_stage(ui, 9, None, None)
        self.assertEqual(ui.scroll.call_count, 2)
        ui.press.assert_not_called()
        ui.route.assert_not_called()

    def test_adjacent_stage_shortcut_and_fallback(self):
        ui = Mock(anchors={})
        frame = self.frame("event_detail")
        ui.wait.return_value = ("event_detail", frame)
        with (
            patch("tasks.event.wait_stage", side_effect=[None, ScreenTimeout(), None]) as verify,
            patch("tasks.event.detail_number", return_value=10),
            patch("tasks.event.choose_stage", return_value=((9, (1124, 187)), self.frame())) as find,
        ):
            open_event_stage(ui, 9, 10, None)
            ui.key.assert_called_once_with(frame, "event_detail", "Left")
            find.assert_not_called()
            open_event_stage(ui, 9, 10, None)
            find.assert_called_once_with(ui, "event_quests", 9)
            ui.press.assert_called_once()
            verify.assert_called_with(ui, "event_detail", 9)

    def test_missing_calibrated_route_falls_back_to_ocr(self):
        frame = self.frame("event_quests", "row_10", "row_11", "row_12")
        detected = [([(0, 0), (0, 60)], "9", 0.99)]
        with (
            patch.dict(self.ui.routes.paths, clear=True),
            patch.object(self.ui, "ocr", return_value=(detected, None)),
        ):
            self.assertEqual(read_event_rows(self.ui, frame), [(165, 9)])

    def test_ocr_exception_does_not_bypass_confirmation(self):
        with patch.object(self.ui, "_engine", side_effect=RuntimeError("inference")):
            self.assertEqual(self.ui.read(self.frame(), (0, 0, 25, 25)), "")
            with self.assertRaises(Stop):
                self.ui.number(self.frame(), (0, 0, 25, 25))

    def test_route_stops_before_second_click(self):
        ui = Mock()
        ui.travel.side_effect = ScreenTimeout()
        with self.assertRaises(ScreenTimeout):
            self.ui.routes.run(ui, "event.open", fallback=True)
        ui.travel.assert_called_once_with("campaign", (105, 168), "event")

    def test_reject_invalid_points_and_sensitive_actions(self):
        with TemporaryDirectory() as d:
            for source, x in (("home", 1280), ("sweep_confirm", 640)):
                data = {
                    "resolution": [1280, 720],
                    "routes": {"a": [{"from": source, "click": [x, 0], "to": "mail"}]},
                }
                Path(d, "bad.json").write_text(json.dumps(data), encoding="utf8")
                with self.assertRaises(Stop):
                    Routes(self.ui.anchors, Path(d))

    def test_only_completed_segments_are_candidates(self):
        prefix = "2026-12-14 09:00:00,000 INFO "
        lines = [
            "开始 邮件 (mail)",
            "home → 点击 (1155, 36)",
            "home → 点击 (1155, 36)",
            "mail → Esc",
            "完成 邮件 (mail)",
            "开始 日程 (schedule)",
            "home → 点击 (211, 652)",
        ]
        runs = list(completed_runs([prefix + line for line in lines]))
        self.assertEqual(len(runs), 1)
        self.assertEqual(len(runs[0][1]), 2)

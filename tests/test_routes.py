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
from services.stages import detail_number, read_event_rows
from tasks.event import event_detail_stars
from tools.extract_routes import completed_runs


class NavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ui = UI(None)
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

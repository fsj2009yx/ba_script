import unittest
from unittest.mock import Mock, patch

import numpy as np

import ba_daily as ba
from core.capture import Frame
from services.sweep import submit_sweep
from strategies.weighted import weighted_sweep_share
from tasks.event import event_detail_stars
from tests.settings import CONFIG, RECOVERY


class RegressionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("ba_daily.load", return_value=CONFIG))

    def test_command_line(self):
        args = ba.parse_args(["--only", "defense", "event", "--reserve-ap", "9", "--event-cap", "8"])
        selected = [step for step in ba.STEPS if step[0] in args.only]
        self.assertEqual([s[0] for s in selected], ["event", "defense"])
        self.assertEqual(ba.STEPS[-1][0], "daily")
        self.assertEqual((args.reserve_ap, args.event_cap), (9, 8))
        with patch("builtins.input", side_effect=["", "2"]), patch("builtins.print"):
            self.assertEqual(ba.select_ap_strategy(args, selected), "2")

    def test_dry_run_never_prompts(self):
        with patch("builtins.input", side_effect=AssertionError):
            self.assertEqual(ba.select_ap_strategy(ba.parse_args(["--dry-run"]), ba.STEPS), "1")

    def test_allocation_by_stage(self):
        for available, expected in [
            (0, [0, 0, 0]),
            (20, [5, 5, 10]),
            (27, [7, 7, 13]),
            (30, [7, 8, 15]),
            (40, [10, 10, 20]),
        ]:
            weights = (2, 1, 1)
            amounts = []
            for start in range(len(weights)):
                count = weighted_sweep_share(available - sum(amounts), weights[start:])
                amounts.append(count)
            self.assertEqual(amounts[::-1], expected)

    def test_stars_in_three_distinct_bands(self):
        pixels = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame = Frame(pixels, (0, 0, 1280, 720))
        for stars, y in enumerate((352, 385, 418), start=1):
            pixels[y : y + 12, 158:170] = (0, 198, 255)
            self.assertEqual(event_detail_stars(frame), stars)

    def test_wrong_cost_or_count_never_confirmed(self):
        for text in ("", "行动点×60进行2次扫荡", "行动点×40进行3次扫荡", "青辉石×40进行2次扫荡"):
            ui = Mock()
            ui.read.return_value = text
            with self.assertRaises(ba.Stop):
                submit_sweep(ui, object(), 2, "行动点", 40)
            ui.accept.assert_not_called()

    def test_asset_bundle(self):
        ui = ba.UI(None, RECOVERY)
        for name in ("home", "event_detail", "sweep_confirm", "arena_ready", "schedule_all"):
            self.assertIn(name, ui.anchors)

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import ba_daily as ba
from core.common import Stop
from core.config import Defaults, FixedStrategy, WeightedStrategy, load
from strategies.plan import allocate
from tasks.event import event

RECOVERY_TOML = """[recovery]
ocr_retries = 2
coordinate_retries = 1
task_retries = 2
page_timeout = 12
loading_timeout = 30
max_same_screen_actions = 3
focus_timeout = 60
continue_on_failure = true
"""
FIXED = """
[[strategies]]
name = "短跑"
kind = "fixed"
per_stage = 2  # 每关上限
"""
WEIGHTED = """
[[strategies]]
name = "优先刷第 11 关"
kind = "weighted"
stages = [10, 11, 12]
weights = [1, 2, 1]
"""
LEGACY = """
[strategy.fixed]
per_stage = 7
[strategy.weighted]
stages = [10, 11, 12]
weights = [3, 1, 5]
"""


class ConfigInitializationTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("core.config.ROOT", root))
        self.path = root / "config.toml"
        self.example = root / "config.toml.example"

    def test_first_help_copies_template_and_preserves_later_edits(self):
        template = ("# 模板注释\r\n" + RECOVERY_TOML + FIXED).encode("utf8")
        self.example.write_bytes(template)
        with redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit) as result:
            ba.parse_args(["--help"])
        self.assertEqual(result.exception.code, 0)
        self.assertIn("短跑", output.getvalue())
        self.assertEqual(self.path.read_bytes(), template)

        personal = (RECOVERY_TOML + WEIGHTED).encode("utf8")
        self.path.write_bytes(personal)
        self.assertIsInstance(load().strategies[0], WeightedStrategy)
        self.assertEqual(self.path.read_bytes(), personal)

    def test_invalid_local_config_is_not_replaced(self):
        self.example.write_text(RECOVERY_TOML + FIXED, encoding="utf8")
        self.path.write_bytes(b"[broken")
        with self.assertRaisesRegex(Stop, "config.toml"):
            load()
        self.assertEqual(self.path.read_bytes(), b"[broken")

    def test_missing_template_does_not_leave_an_empty_config(self):
        with self.assertRaisesRegex(Stop, "config.toml.example"):
            load()
        self.assertFalse(self.path.exists())

    def test_missing_explicit_path_is_not_initialized(self):
        self.example.write_text(RECOVERY_TOML + FIXED, encoding="utf8")
        custom = self.path.with_name("custom.toml")
        with self.assertRaisesRegex(Stop, "custom.toml"):
            load(custom)
        self.assertFalse(custom.exists())
        self.assertFalse(self.path.exists())


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "config.toml"

    def read(self, body, recovery=RECOVERY_TOML):
        self.path.write_text(recovery + body, encoding="utf8")
        return load(self.path)

    def test_order_and_values(self):
        config = self.read(WEIGHTED + FIXED + WEIGHTED.replace("10, 11, 12", "7, 8, 9"))
        self.assertEqual(config.defaults, Defaults())
        self.assertEqual(config.strategies[0], WeightedStrategy("优先刷第 11 关", ((10, 1), (11, 2), (12, 1))))
        self.assertEqual(config.strategies[1], FixedStrategy("短跑", 2))
        self.assertEqual(config.strategies[2].stage_weights, ((7, 1), (8, 2), (9, 1)))
        self.assertEqual(len(self.read(FIXED).strategies), 1)

    def test_weighted_stages_are_explicit_and_variable_length(self):
        for stages, weights in (
            ([12], [1]), ([9, 12], [3, 1]), ([9, 10, 11, 12], [1, 1, 2, 2]),
            ([2, 4, 6, 8, 10], [5, 4, 3, 2, 1]),
        ):
            with self.subTest(stages=stages):
                body = WEIGHTED.replace("[10, 11, 12]", str(stages)).replace("[1, 2, 1]", str(weights))
                strategy = self.read(body).strategies[0]
                self.assertEqual(strategy.stage_weights, tuple(zip(stages, weights, strict=True)))
        with self.assertRaisesRegex(Stop, "stages"):
            self.read(WEIGHTED.replace("[10, 11, 12]", "[]").replace("[1, 2, 1]", "[]"))

    def test_window_names_require_nonempty_titles(self):
        self.assertEqual(
            self.read(FIXED).defaults.window_names,
            ("ブルーアーカイブ", "Blue Archive", "蔚蓝档案", "BlueArchive", "ブルアカ"),
        )
        for value in ('"游戏"', '[]', '[""]', '["游戏", "  "]', '[false]', '["游戏", 1]'):
            with self.subTest(value=value), self.assertRaisesRegex(Stop, "defaults.window_names"):
                self.read(f"[defaults]\nwindow_names = {value}\n" + FIXED)

    def test_schedule_locations_are_an_ordered_subset(self):
        self.assertEqual(self.read(FIXED).defaults.schedule_locations, (2, 1, 3, 4, 5))
        for value in ("[]", "[0]", "[13]", "[3, 3]", "[false]", '["1"]', "2", "[2.0]"):
            with self.subTest(value=value), self.assertRaisesRegex(Stop, "schedule_locations"):
                self.read(f"[defaults]\nschedule_locations = {value}\n" + FIXED)
        settings = self.read("[defaults]\nschedule_locations = [12, 6, 2]\n" + FIXED)
        self.assertEqual(settings.defaults.schedule_locations, (12, 6, 2))

    def test_legacy_is_converted_only_in_memory(self):
        with self.assertLogs("BA", "WARNING") as log:
            fixed, weighted = self.read(LEGACY).strategies
        self.assertIn("[[strategies]]", " ".join(log.output))
        self.assertEqual(fixed.per_stage, 7)
        self.assertEqual(weighted.stage_weights, ((10, 3), (11, 1), (12, 5)))
        self.assertEqual(self.path.read_text(encoding="utf8"), RECOVERY_TOML + LEGACY)

    def test_invalid_structure(self):
        for body in (
            "", "[strategies]", "[[strategies]]", FIXED + LEGACY, "[strategy.fixed]\nper_stage=2",
            LEGACY + "name='覆盖'\n", FIXED + "id=2", FIXED + "weights=[1,2,3]",
            FIXED.replace("短跑", "  "), FIXED.replace("fixed", "other"), WEIGHTED + "per_stage=2",
            "[defaults]\nreserve=2" + FIXED, "[typo]" + FIXED,
        ):
            with self.subTest(body=body), self.assertRaisesRegex(Stop, "config.toml"):
                self.read(body)
        for header in ("strategies = []", 'strategies = ["fixed"]', "strategies = 3"):
            with self.subTest(header=header), self.assertRaises(Stop):
                self.read("\n", header + "\n" + RECOVERY_TOML)

    def test_bad_third_item_names_field_and_position(self):
        cases = {
            "weights": ["[1, 2]", "[1, 0, 3]", "[1, true, 3]", "[1, 2.0, 3]", '["1", 2, 3]', "1"],
            "stages": ["[]", "[1, 1, 2]", "[12, 11, 10]", "[98, 99, 100]", "[0, 1, 2]"],
            "per_stage": ["false", "0", "-1", "100", '"2"'],
        }
        for field, values in cases.items():
            template = FIXED if field == "per_stage" else WEIGHTED
            prefix = template.split(field + " =")[0]
            suffix = template.split(field + " =")[1].split("\n", 1)[1]
            for value in [None, *values]:
                line = "" if value is None else f"{field} = {value}\n"
                with self.subTest(field=field, value=value), self.assertRaisesRegex(Stop, f"第 3 项.*{field}"):
                    self.read(FIXED + WEIGHTED + prefix + line + suffix)

    def test_recovery_and_defaults_are_strict(self):
        for name, value in (("reserve_ap", "true"), ("event_cap", "-1"), ("event_stage", "100"),
                            ("arena_row", "0"), ("bounty_area", "6")):
            with self.subTest(name=name), self.assertRaisesRegex(Stop, name):
                self.read(f"[defaults]\n{name} = {value}\n" + FIXED)
        for before, after in (("true", "1"), ("= 60", "= -1"), ("= 12", "= 0"), ("= 2", "= 6")):
            with self.subTest(after=after), self.assertRaisesRegex(Stop, "recovery"):
                self.read(FIXED, RECOVERY_TOML.replace(before, after))
        config = self.read("[defaults]\nreserve_ap=999\nevent_cap=0\n" + FIXED)
        self.assertEqual(config.defaults, Defaults(reserve_ap=999, event_cap=0))


class ConfiguredRunTests(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "config.toml"
        self.path = path
        self.load = self.enterContext(patch("ba_daily.load", side_effect=lambda: load(path)))
        self.client = self.enterContext(patch("ba_daily.Client"))
        self.ui = self.enterContext(patch("ba_daily.UI"))
        self.steps = self.enterContext(patch("ba_daily.run_steps", return_value=0))
        self.enterContext(patch("ba_daily.init_logging", return_value="test"))
        self.enterContext(patch("ba_daily.KERNEL32", **{"GetLastError.return_value": 0}))
        self.prompt = self.enterContext(patch("builtins.input", side_effect=AssertionError("不应询问")))

    def write(self, body):
        self.path.write_text(RECOVERY_TOML + body, encoding="utf8")

    def run_event(self, *options):
        self.assertEqual(ba.main(["--only", "event", *options]), 0)
        return self.steps.call_args.args[1]

    def test_help_prompt_and_cli_share_order(self):
        first = FIXED.replace("= 2", "= 4") + WEIGHTED.replace("[1, 2, 1]", "[1, 1, 2]")
        self.write(first + WEIGHTED + FIXED)
        with redirect_stdout(io.StringIO()) as help_text, self.assertRaises(SystemExit) as result:
            ba.main(["--help"])
        self.assertEqual(result.exception.code, 0)
        self.assertIn("--ap-strategy {1,2,3,4}", help_text.getvalue())
        self.assertIn("3. 优先刷第 11 关 · 10/11/12 关按 1∶2∶1 分配", help_text.getvalue())
        self.assertIn("4. 短跑", help_text.getvalue())
        self.prompt.side_effect = ["5", " 3 "]
        with redirect_stdout(io.StringIO()) as menu:
            interactive = self.run_event()
        self.assertIn("1 / 2 / 3 / 4", menu.getvalue())
        self.assertEqual(interactive.ap_strategy, "3")
        third = self.run_event("--ap-strategy", "3")
        fourth = self.run_event("--ap-strategy", "4")
        self.assertEqual(interactive.strategy, third.strategy)
        costs = {12: 20, 11: 20, 10: 20}
        self.assertEqual(allocate(240, costs, third.strategy), {12: 3, 11: 6, 10: 3})
        self.assertEqual(allocate(240, costs, fourth.strategy), {12: 2, 11: 2, 10: 2})
        self.write(first + FIXED + WEIGHTED)
        self.assertEqual(self.run_event("--ap-strategy", "3").strategy, fourth.strategy)
        self.assertEqual(self.run_event("--ap-strategy", "4").strategy, third.strategy)
        self.assertEqual(self.prompt.call_count, 2)

    def test_menu_for_four_stages_and_single_stage(self):
        four = WEIGHTED.replace("[10, 11, 12]", "[9, 10, 11, 12]").replace("[1, 2, 1]", "[1, 1, 2, 2]")
        single = WEIGHTED.replace("[10, 11, 12]", "[12]").replace("[1, 2, 1]", "[1]")
        self.write(four + single)
        menu = ba.strategy_menu(ba.parse_args([]).catalog)
        self.assertIn("9/10/11/12 关按 1∶1∶2∶2 分配", menu)
        self.assertIn("活动只扫第 12 关", menu)

    def test_defaults_and_explicit_zero_reach_scheduler_and_task(self):
        self.write("[defaults]\nreserve_ap=40\nevent_cap=8\nevent_stage=7\nbounty_area=4\narena_row=1\n" + WEIGHTED)
        args = self.run_event("--ap-strategy", "1")
        self.assertEqual(self.load.call_count, 1)
        self.assertEqual((args.reserve_ap, args.event_cap, args.event_stage), (40, 8, 7))
        self.assertEqual((args.bounty_area, args.arena_row), (4, 1))
        self.client.assert_called_once_with(None, window_names=Defaults().window_names, focus_timeout=60)
        self.assertIs(self.ui.call_args.args[1], args.recovery)
        with patch("ba_daily.describe_steps") as describe:
            overridden = self.run_event("--event-cap", "0", "--reserve-ap", "0", "--event-stage", "0")
        self.assertEqual(describe.call_args.kwargs["event_cap"], 0)
        self.assertEqual((overridden.reserve_ap, overridden.event_cap, overridden.event_stage), (0, 0, 0))
        event(self.ui.return_value, overridden)
        self.ui.return_value.route.assert_not_called()

    def test_configured_titles_reach_help_and_client(self):
        self.write('[defaults]\nwindow_names = [" 自定义标题 ", "Game 100%"]\n' + FIXED)
        with redirect_stdout(io.StringIO()) as help_text, self.assertRaises(SystemExit):
            ba.parse_args(["--help"])
        self.assertIn("自定义标题、Game 100%", help_text.getvalue())
        self.run_event("--ap-strategy", "1")
        self.client.assert_called_once_with(None, window_names=("自定义标题", "Game 100%"), focus_timeout=60)
        self.run_event("--ap-strategy", "1", "--window", "临时标题")
        self.client.assert_called_with("临时标题", window_names=("自定义标题", "Game 100%"), focus_timeout=60)

    def test_cli_overrides_location_order_and_bounty(self):
        self.write("[defaults]\nschedule_locations = [4, 2]\nbounty_area = 3\n" + WEIGHTED)
        self.assertEqual(ba.main(["--only", "schedule", "bounty"]), 0)
        args = self.steps.call_args.args[1]
        self.assertEqual((args.schedule_locations, args.bounty_area), ((4, 2), 3))
        self.assertEqual(ba.main(["--only", "schedule", "bounty", "--schedule-locations",
                                  "3", "1", "--bounty-area", "5"]), 0)
        args = self.steps.call_args.args[1]
        self.assertEqual((args.schedule_locations, args.bounty_area), ((3, 1), 5))

    def test_no_prompt_for_non_event_or_read_only(self):
        self.write(WEIGHTED + FIXED)
        self.assertEqual(ba.main(["--only", "defense"]), 0)
        self.assertEqual(self.steps.call_args.args[1].ap_strategy, "1")
        self.ui.return_value.wait.return_value = ("home", object())
        self.ui.return_value.ratio.return_value = (210, 240)
        self.assertEqual(ba.main(["--dry-run", "--ap-strategy", "2"]), 0)
        self.client.assert_called_with(None, window_names=Defaults().window_names, focus_timeout=0)
        self.client.return_value.focus.assert_called_with(allow_switch=False)
        self.steps.assert_called_once()

    def test_invalid_file_or_options_stop_before_client(self):
        for body, options, expected in (
            (FIXED + WEIGHTED + FIXED.replace("= 2", "= true"), [], "第 3 项 per_stage"),
            ("[[strategies]", [], "line"),
            (FIXED, ["--ap-strategy", "2"], "--ap-strategy"),
            (FIXED, ["--event-cap", "100"], "--event-cap"),
            (FIXED, ["--window", "  "], "--window"),
            ("[defaults]\nwindow_names = []\n" + FIXED, [], "window_names"),
            (FIXED, ["--schedule-locations", "1", "1"], "schedule"),
            (FIXED, ["--schedule-locations", "0"], "schedule"),
            (FIXED, ["--bounty-area", "0"], "--bounty-area"),
        ):
            self.write(body)
            with self.subTest(options=options), redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(SystemExit) as result:
                    ba.main(options)
                self.assertEqual(result.exception.code, 2)
                self.assertIn(expected, err.getvalue())
        self.client.assert_not_called()
        self.ui.assert_not_called()

    def test_eof_lists_only_configured_options(self):
        self.write(WEIGHTED + FIXED + FIXED)
        self.prompt.side_effect = EOFError
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(Stop, "1 / 2 / 3"):
            ba.select_ap_strategy(ba.parse_args([]), ba.STEPS)

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from core.common import Stop
from core.config import Defaults, FixedStrategy, WeightedStrategy, load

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
            "stages": ["[1, 3, 4]", "[1, 1, 2]", "[12, 11, 10]", "[98, 99, 100]", "[0, 1, 2]"],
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

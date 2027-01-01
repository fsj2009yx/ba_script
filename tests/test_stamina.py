import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import ClassVar
from unittest.mock import Mock, patch

from core.common import Stop
from core.config import FixedStrategy, WeightedStrategy
from services.journal import SweepJournal, UncertainSweep
from services.sweep import submit_sweep
from strategies.plan import allocate
from tasks.event import event
from tests.settings import FIXED, WEIGHTED


class BudgetTests(unittest.TestCase):
    weights: ClassVar = {12: 2, 11: 1, 10: 1}
    costs = dict.fromkeys(weights, 20)

    def test_integer_shares(self):
        for ap in range(2001):
            plan = allocate(ap, self.costs, WEIGHTED)
            count = ap // 20
            self.assertEqual(sum(plan.values()), count)
            for stage, weight in self.weights.items():
                self.assertLess(abs(plan[stage] - count * weight / 4), 1)

    def test_caps_and_reserve(self):
        for strategy in (FIXED, WEIGHTED):
            plan = allocate(500, self.costs, strategy, cap=6, reserve=400)
            self.assertEqual(sum(plan.values()), 5)
            plan = allocate(500, self.costs, strategy, cap=6)
            self.assertEqual(sum(plan.values()), 6)
        self.assertEqual(allocate(556, self.costs, FIXED), dict.fromkeys(self.weights, 4))
        self.assertEqual(allocate(556, self.costs, WEIGHTED), {12: 13, 11: 7, 10: 7})

    def test_custom_weights_rounding_and_different_prices(self):
        strategy = WeightedStrategy("取整", ((10, 1), (11, 3), (12, 3)))
        self.assertEqual(allocate(60, self.costs, strategy), {12: 1, 11: 2, 10: 0})
        prices = {10: 20, 11: 10, 12: 30}
        plan = allocate(240, prices, WEIGHTED, cap=8, reserve=40)
        self.assertEqual(list(plan.items()), [(12, 3), (11, 3), (10, 2)])
        self.assertEqual(sum(prices[s] * count for s, count in plan.items()), 160)
        self.assertEqual(allocate(10, prices, WEIGHTED, reserve=20), dict.fromkeys(prices, 0))
        self.assertEqual(allocate(60, prices, FixedStrategy("两次", 2)), {12: 2, 11: 0, 10: 0})

    def test_two_stars_on_stage_eleven_blocks_entire_weighted_plan(self):
        ui = Mock()
        ui.wait.return_value = ("event_detail", Mock())
        args = Mock(event_stage=0, strategy=WEIGHTED, event_cap=None, reserve_ap=0)
        with (
            patch("tasks.event.event_tail", return_value=(tuple(self.weights), self.costs)),
            patch("tasks.event.open_event_stage"),
            patch("tasks.event.event_detail_stars", side_effect=[3, 2, 3]),
            patch("tasks.event.stage_price", return_value=(556, 240, 20)),
            patch("tasks.event.sweep_ap_stage") as sweep,
            self.assertRaisesRegex(Stop, "11"),
        ):
            event(ui, args)
        sweep.assert_not_called()


class EventTests(unittest.TestCase):
    """保留真实的预算与进度处理，只替换游戏画面和扫荡提交。"""

    def setUp(self):
        self.folder = self.enterContext(TemporaryDirectory())
        self.ui = Mock(journal=SweepJournal(self.folder, "first", "event"))
        self.ui.wait.return_value = ("event_detail", Mock())
        self.args = Mock(event_stage=0, strategy=WEIGHTED, ap_strategy="3", event_cap=None, reserve_ap=0)
        self.tail = self.enterContext(patch("tasks.event.event_tail"))
        self.tail.return_value = ((12, 11, 10), dict.fromkeys((12, 11, 10)))
        self.open_stage = self.enterContext(patch("tasks.event.open_event_stage"))
        self.stars = self.enterContext(patch("tasks.event.event_detail_stars", return_value=3))
        self.price = self.enterContext(patch("tasks.event.stage_price", return_value=(240, 240, 20)))
        self.sweep = self.enterContext(patch("tasks.event.sweep_ap_stage", return_value=1))

    def sweeps(self):
        return [(call.args[4], call.args[5]) for call in self.sweep.call_args_list]

    def test_actual_strategy_controls_dispatch_and_eligibility(self):
        self.args.strategy = WeightedStrategy("自定义", ((7, 1), (8, 2), (9, 1)))
        event(self.ui, self.args)
        self.tail.assert_not_called()
        self.assertEqual(self.sweeps(), [(9, 3), (8, 6), (7, 3)])
        policy = self.ui.journal.data["policy"]
        self.assertEqual(policy["strategy"], "weighted")
        self.assertEqual(policy["stages"], {"7": 1, "8": 2, "9": 1})
        self.assertNotIn("fixed", policy)

    def test_four_stages_checked_before_any_submission(self):
        self.args.strategy = WeightedStrategy("四关", ((9, 1), (10, 1), (11, 2), (12, 2)))

        def checked_sweep(*args):
            self.assertEqual(self.price.call_count, 4)
            return args[5]

        self.sweep.side_effect = checked_sweep
        event(self.ui, self.args)
        self.assertEqual([c.args[2] for c in self.price.call_args_list], [12, 11, 10, 9])
        self.assertEqual(self.sweeps(), [(12, 4), (11, 4), (10, 2), (9, 2)])
        self.assertEqual(self.ui.journal.data["policy"]["stages"], {"12": 2, "11": 2, "10": 1, "9": 1})
        self.tail.assert_not_called()

    def test_fourth_stage_failure_blocks_entire_plan(self):
        self.args.strategy = WeightedStrategy("四关", ((9, 1), (10, 1), (11, 2), (12, 2)))
        self.stars.side_effect = [3, 3, 3, 2]
        with self.assertRaisesRegex(Stop, "09"):
            event(self.ui, self.args)
        self.stars.side_effect = None
        self.open_stage.side_effect = [None, None, None, Stop("无法定位 09")]
        with self.assertRaisesRegex(Stop, "09"):
            event(self.ui, self.args)
        self.sweep.assert_not_called()
        self.assertFalse(self.ui.journal.data)

    def test_single_weighted_target_needs_no_cli_override(self):
        self.args.strategy = WeightedStrategy("单关", ((12, 1),))
        self.args.reserve_ap = 20
        self.args.event_cap = 5
        self.price.return_value = (140, 240, 20)
        event(self.ui, self.args)
        self.price.assert_called_once_with(self.ui, "event_detail", 12)
        self.assertEqual(self.sweeps(), [(12, 5)])
        self.tail.assert_not_called()

    def test_nonconsecutive_targets_only_use_selected_stages(self):
        self.args.strategy = WeightedStrategy("跳关", ((9, 1), (12, 2)))
        event(self.ui, self.args)
        self.assertEqual(self.sweeps(), [(12, 8), (9, 4)])
        self.assertEqual([c.args[2] for c in self.price.call_args_list], [12, 9])

    def test_fixed_skips_only_ineligible_stage_even_on_number_two(self):
        self.args.ap_strategy = "2"
        self.args.strategy = FixedStrategy("自定义", 2)
        self.stars.side_effect = [3, 2, 3]
        with self.assertLogs("BA", "WARNING"):
            event(self.ui, self.args)
        self.assertEqual(self.sweeps(), [(12, 2), (10, 2)])
        self.assertEqual(self.ui.journal.data["policy"]["fixed"], 2)

    def test_single_stage_override_outside_configured_tail(self):
        self.args.event_stage = 7
        self.args.reserve_ap = 20
        self.args.event_cap = 5
        self.price.return_value = (140, 240, 20)
        for strategy, expected in ((FIXED, 4), (WEIGHTED, 5)):
            self.sweep.reset_mock()
            self.ui.journal = SweepJournal(self.folder, "single", "event")
            self.args.strategy = strategy
            event(self.ui, self.args)
            self.assertEqual(self.sweeps(), [(7, expected)])
            self.assertEqual(self.ui.journal.data["policy"]["stages"], {"7": 1})
            self.assertIs(self.args.strategy, strategy)
        self.tail.assert_not_called()

    def test_missing_price_blocks_weighted_group(self):
        self.price.side_effect = [(240, 240, 20), (240, 240, None), (240, 240, 20)]
        with self.assertRaisesRegex(Stop, "单价"):
            event(self.ui, self.args)
        self.sweep.assert_not_called()
        self.assertFalse(self.ui.journal.data)

    def test_no_sweeps_available(self):
        self.price.return_value = (5, 240, None)
        self.assertEqual(event(self.ui, self.args), "无可分配的扫荡次数")
        self.sweep.assert_not_called()

    def test_resume_ignores_name_and_menu_position_but_checks_weights(self):
        event(self.ui, self.args)
        self.ui.journal.prepare(12, 6, 120, 240)
        self.ui.journal.settle(120)
        self.sweep.reset_mock()
        self.price.return_value = (120, 240, 20)
        self.ui.journal = SweepJournal(self.folder, "retry", "event")
        previous = self.ui.journal.path.read_bytes()
        self.args.strategy = WeightedStrategy("不同关卡", ((9, 1), (10, 1), (11, 1), (12, 2)))
        with self.assertRaises(UncertainSweep):
            event(self.ui, self.args)
        self.args.strategy = WeightedStrategy("不同权重", ((10, 2), (11, 1), (12, 1)))
        with self.assertRaises(UncertainSweep):
            event(self.ui, self.args)
        self.sweep.assert_not_called()
        self.assertEqual(self.ui.journal.path.read_bytes(), previous)
        self.args.ap_strategy = "1"
        self.args.strategy = replace(WEIGHTED, name="重命名")
        event(self.ui, self.args)
        self.assertEqual(self.sweeps(), [(11, 3), (10, 3)])


class JournalTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.j = SweepJournal(self.path, "first", "event")
        self.plan = {12: 2, 11: 1, 10: 1}
        self.j.start(80, self.plan, {"strategy": 2})

    def test_submission_order_and_ambiguous_restart(self):
        ui = Mock(journal=self.j)
        ui.read.return_value = "行动点×40进行2次扫荡"

        def lost(*args):
            SweepJournal(self.path, "restart", "event").check()
            self.fail("未在 Enter 前写入进度")

        ui.accept.side_effect = lost
        with self.assertRaises(UncertainSweep):
            submit_sweep(ui, Mock(), 2, "行动点", 40, stage=12, balance=80)
        ui.accept.assert_called_once()
        with self.assertRaises(UncertainSweep):
            self.j.prepare(12, 2, 40, 80)
        with self.assertRaises(UncertainSweep):
            self.j.settle(80)

    def test_corrupted_record_cannot_increase_budget(self):
        self.j.data["completed"] = {"12": -1}
        self.j.save()
        with self.assertRaises(UncertainSweep):
            SweepJournal(self.path, "restart", "event")

    def test_legacy_event_policy_is_compared_by_effective_parameters(self):
        for number, kind in (("1", "fixed"), ("2", "weighted")):
            with self.subTest(number=number), TemporaryDirectory() as folder:
                previous = SweepJournal(folder, "old", "event")
                policy = {
                    "strategy": number,
                    "stages": {12: 2 if number == "2" else 1, 11: 1, 10: 1},
                    "costs": {12: 20, 11: 20, 10: 20},
                    "fixed": 4,
                    "cap": 4,
                    "reserve": 0,
                }
                previous.start(80, self.plan, policy)
                previous.prepare(12, 1, 20, 80)
                previous.settle(60)
                current = {**policy, "strategy": kind}
                if kind == "weighted":
                    del current["fixed"]
                restarted = SweepJournal(folder, "new", "event")
                for field in ("cap", "reserve", "fixed", "costs", "stages"):
                    with self.assertRaises(UncertainSweep):
                        restarted.start(60, self.plan, {**current, field: 9})
                left = restarted.start(60, self.plan, current)
                self.assertEqual(left, {12: 1, 11: 1, 10: 1})
                self.assertEqual(restarted.data["policy"]["strategy"], kind)

    def test_partial_resume(self):
        self.j.prepare(12, 2, 40, 80)
        self.j.settle(41)
        other = SweepJournal(self.path, "restart", "event")
        with self.assertRaises(UncertainSweep):
            other.start(41, self.plan, {"strategy": 1})
        left = other.start(41, {12: 1, 11: 1, 10: 0}, {"strategy": 2})
        self.assertEqual(left, {12: 0, 11: 1, 10: 1})
        with self.assertRaises(Stop):
            other.prepare(12, 1, 20, 41)
        for stage, balance in ((11, 41), (10, 21)):
            other.prepare(stage, 1, 20, balance)
            other.settle(balance - 20)
        self.assertTrue(SweepJournal(self.path, "again", "event").complete())
        other.finish()
        self.assertFalse(other.path.exists())
        self.assertTrue(other.archive.exists())

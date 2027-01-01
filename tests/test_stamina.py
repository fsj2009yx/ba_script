import unittest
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

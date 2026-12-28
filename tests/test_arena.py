"""用可控的时钟跑完整调度，不连接客户端、不消耗票券。"""

import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from tasks.arena import cooldown_seconds
from tasks.base import STEPS
from tasks.runner import describe_steps, run_steps


class ArenaTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.ready_at = 0
        self.tickets = 5
        self.cooldown = 27
        self.order = []
        self.durations = {
            "signin": 10,
            "mail": 10,
            "cafe": 48,
            "schedule": 57,
            "bounty": 18,
            "event": 82,
            "defense": 17,
            "daily": 20,
        }
        self.actions = {}
        self.ui = Mock(ocr_failures=0, fallbacks=0)
        self.ui.client.active_time.side_effect = lambda: self.now
        self.ui.client.last = None
        self.ui.wait.return_value = ("arena", object())
        self.ui.remaining.side_effect = lambda *_: self.tickets
        self.ui.has.side_effect = lambda _, name: name == "arena_ready" and self.now >= self.ready_at
        self.ui.read.side_effect = lambda *_: f"00:{math.ceil(self.ready_at - self.now):02d}"
        self.ui.lobby.side_effect = lambda _: self.advance(5)
        self.ui.back_to_campaign.side_effect = lambda _: self.advance(2)
        self.ui.open_campaign.side_effect = lambda: self.advance(3)
        self.ui.route.side_effect = lambda _: self.advance(2)
        self.fight = self.enterContext(patch("tasks.arena.fight", side_effect=self.battle))
        self.prizes = self.enterContext(patch("tasks.arena.collect_prizes"))
        self.sleep = self.enterContext(patch("tasks.arena.time.sleep", side_effect=self.advance))
        self.enterContext(patch("tasks.runner.recover_home"))
        folder = self.enterContext(TemporaryDirectory())
        self.args = Mock(ap_strategy="2", log_dir=Path(folder), arena_row=3, event_cap=None)

    def advance(self, seconds):
        self.now += seconds

    def battle(self, ui, args):
        self.assertGreaterEqual(self.now, self.ready_at)
        self.assertGreater(self.tickets, 0)
        self.order.append("fight")
        ui.inflight = True
        self.tickets -= 1
        self.advance(9)
        self.ready_at = self.now + self.cooldown
        return True

    def action(self, name):
        def task(ui, args, **kwargs):
            self.order.append(name)
            self.advance(self.durations[name])

        return self.actions.get(name, task)

    def execute(self, *only):
        steps = [
            (k, label, action if k == "arena" else self.action(k))
            for k, label, action in STEPS
            if not only or k in only
        ]
        with self.assertLogs("BA") as logs:
            code = run_steps(self.ui, self.args, "fake", steps)
        self.log = "\n".join(logs.output)
        return code

    def test_full_schedule(self):
        self.assertEqual(self.execute(), 0)
        self.assertEqual(
            self.order,
            [
                "fight",
                "signin",
                "mail",
                "fight",
                "cafe",
                "fight",
                "schedule",
                "fight",
                "bounty",
                "fight",
                "event",
                "defense",
                "daily",
            ],
        )
        self.prizes.assert_called_once()
        self.ui.back_to_campaign.assert_called_once_with("arena")
        self.assertIn("已核对 5 场，穿插 4 次", self.log)
        self.assertEqual(self.tickets, 0)
        # 同一组任务顺序执行时，竞技场往返一次，悬赏单独往返大厅约 6 秒。
        sequential = sum(self.durations.values()) + 6 + 10 + 5 * 9 + 4 * self.cooldown
        self.assertGreater(sequential - self.now, 60)

    def test_short_task_waits_only_remainder(self):
        self.tickets = 2
        self.assertEqual(self.execute("arena", "mail", "daily"), 0)
        self.assertEqual(self.order, ["fight", "mail", "fight", "daily"])
        self.assertGreater(self.sleep.call_count, 0)
        self.assertLess(self.sleep.call_count * 0.9, 9)

    def test_initial_cooldown_and_fewer_tickets(self):
        self.tickets = 2
        self.ready_at = 30
        self.assertEqual(self.execute("arena", "cafe", "schedule", "daily"), 0)
        self.assertEqual(self.order, ["cafe", "fight", "schedule", "fight", "daily"])
        self.sleep.assert_not_called()

    def test_zero_or_last_ticket_no_extra_visit(self):
        for tickets in (0, 1):
            with self.subTest(tickets=tickets):
                self.order.clear()
                self.tickets = tickets
                self.ui.route.reset_mock()
                self.assertEqual(self.execute("arena", "mail", "daily"), 0)
                self.assertEqual(self.order, ["fight"] * tickets + ["mail", "daily"])
                self.ui.route.assert_called_once_with("arena.open")

    def test_no_jobs_or_only_final_claim_no_extra_visit(self):
        self.tickets = 3
        self.assertEqual(self.execute("arena", "daily"), 0)
        self.assertEqual(self.order, ["fight", "fight", "fight", "daily"])
        self.ui.route.assert_called_once_with("arena.open")
        self.assertGreater(self.sleep.call_count, 0)

    def test_short_cooldown_stays_on_page(self):
        self.tickets = 2
        self.cooldown = 4
        self.assertEqual(self.execute("arena", "mail"), 0)
        self.assertEqual(self.order, ["fight", "fight", "mail"])
        self.ui.route.assert_called_once_with("arena.open")

    def test_timer_and_description(self):
        self.ui.has.side_effect = None
        self.ui.has.return_value = False
        self.ui.read.side_effect = ["--:--", "00:00", "00:23", "00:60", "??"]
        self.assertEqual([cooldown_seconds(self.ui, None) for _ in range(5)], [0, 0, 23, None, None])
        self.assertIn("签到＋邮件", describe_steps(STEPS))
        self.assertTrue(describe_steps(STEPS).endswith("工作任务全部领取"))
        self.assertEqual(describe_steps(STEPS[:1]), "战术对抗赛")
        self.assertEqual(describe_steps([STEPS[0], STEPS[6]], event_cap=0), "战术对抗赛 → 活动扫荡")

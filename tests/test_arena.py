"""用可控的时钟跑完整调度，不连接客户端、不消耗票券。"""

import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

from core.common import ScreenTimeout, Stop
from core.navigator import UI
from tasks.arena import ArenaSession, arena, cooldown_seconds, fight
from tasks.base import STEPS
from tasks.bounty import bounty
from tasks.runner import describe_steps, run_steps
from tests.settings import RECOVERY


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
        self.ui = Mock(ocr_failures=0, fallbacks=0, recovery=RECOVERY)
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

    def test_no_arena_preserves_only_and_order(self):
        self.assertEqual(self.execute("mail", "defense", "event", "daily"), 0)
        self.assertEqual(self.order, ["mail", "event", "defense", "daily"])
        self.ui.route.assert_not_called()

    def test_failed_event_blocks_defense_but_not_arena_or_daily(self):
        self.tickets = 3
        self.actions["event"] = Mock(side_effect=Stop("无法核对活动关卡"))
        self.assertEqual(self.execute("arena", "event", "defense", "daily"), 1)
        self.assertEqual(self.order, ["fight", "fight", "fight", "daily"])
        self.assertIn("活动未完成，保留体力", self.log)

    def test_zero_event_cap_avoids_a_trip_unless_defense_is_pending(self):
        self.tickets = 2
        self.args.event_cap = 0
        self.assertEqual(self.execute("arena", "event", "daily"), 0)
        self.assertEqual(self.order, ["fight", "fight", "event", "daily"])
        self.ui.route.assert_called_once_with("arena.open")
        self.order.clear()
        self.tickets = 2
        self.assertEqual(self.execute("arena", "event", "defense", "daily"), 0)
        self.assertEqual(self.order, ["fight", "event", "defense", "fight", "daily"])

    def test_unexpected_ticket_change_blocks_next_sortie(self):
        self.tickets = 2
        self.actions["mail"] = lambda *_: setattr(self, "tickets", 0)
        self.assertEqual(self.execute("arena", "mail", "daily"), 1)
        self.assertEqual(self.order, ["fight", "daily"])
        self.assertIn("重返竞技场时票券变化异常", self.log)

    def test_result_timeout_never_resubmitted(self):
        def timeout(ui, args):
            ui.inflight = True
            raise ScreenTimeout("未看到结算")

        self.fight.side_effect = timeout
        self.assertEqual(self.execute("arena", "mail", "daily"), 1)
        self.fight.assert_called_once()
        self.assertEqual(self.order, ["mail", "daily"])

    def test_opponent_changed_does_not_use_a_break(self):
        def fight(ui, args):
            if self.fight.call_count == 1:
                return False
            return self.battle(ui, args)

        self.fight.side_effect = fight
        self.tickets = 2
        self.assertEqual(self.execute("arena", "mail"), 0)
        self.assertEqual(self.fight.call_count, 3)
        self.assertEqual(self.order, ["fight", "mail", "fight"])

    def test_timer_unreadable_after_a_confirmed_battle(self):
        self.ui.read.side_effect = None
        self.ui.read.return_value = ""
        self.tickets = 2
        self.assertEqual(self.execute("arena", "cafe"), 0)
        self.assertEqual(self.order, ["fight", "cafe", "fight"])

    def test_no_tickets_in_bounty_returns_directly_to_campaign(self):
        self.tickets = 2
        self.actions["bounty"] = bounty
        self.ui.remaining.side_effect = lambda _, name, box: self.tickets if name == "arena" else 0
        self.assertEqual(self.execute("arena", "bounty"), 0)
        self.assertEqual(self.order, ["fight", "fight"])
        self.assertEqual([c.args[0] for c in self.ui.back_to_campaign.call_args_list], ["arena", "bounty"])
        self.ui.lobby.assert_called_once_with("arena")

    def test_campaign_navigation_from_both_pages(self):
        self.ui.wait.return_value = ("campaign", None)
        UI.open_campaign(self.ui)
        self.ui.route.assert_not_called()
        self.ui.wait.return_value = ("home", None)
        UI.open_campaign(self.ui)
        self.ui.route.assert_called_once_with("common.campaign")
        UI.back_to_campaign(self.ui, "bounty_list")
        self.assertEqual([c.args[2] for c in self.ui.travel.call_args_list], ["bounty", "campaign"])

    def test_direct_arena_call_stays_until_empty(self):
        self.tickets = 2
        session = ArenaSession()
        self.assertIsNone(arena(self.ui, self.args, session=session))
        self.assertEqual((session.tickets, session.battles, session.breaks), (0, 2, 0))
        self.ui.route.assert_called_once_with("arena.open")

    def test_confirmed_sortie_checks_skip_and_waits_for_ticket_verification(self):
        self.ui.wait.side_effect = [
            ("arena_party", "party"),
            ("arena_skip", "checked"),
            ("arena_win", "win"),
        ]
        self.ui.has.side_effect = lambda _, name: name == "arena_skip_label"
        self.assertTrue(fight(self.ui, self.args))
        self.ui.travel.assert_called_once_with("arena", (739, 548), "arena_opponent")
        self.ui.press.assert_called_once_with("party", "arena_skip_label", (1126, 604))
        self.assertEqual(
            self.ui.confirm.call_args_list,
            [call("arena_opponent", (641, 572)), call("arena_sortie", (1168, 670))],
        )
        self.ui.accept.assert_called_once_with("win", "arena_win", (644, 529))
        self.assertTrue(self.ui.inflight)

    def test_rank_change_clears_submission_flag(self):
        self.ui.wait.side_effect = [("arena_party", "party"), ("arena_changed", "changed")]
        self.ui.has.side_effect = lambda _, name: name == "arena_skip"
        self.assertFalse(fight(self.ui, self.args))
        self.ui.press.assert_not_called()
        self.ui.accept.assert_called_once_with("changed", "arena_changed", (640, 505))
        self.assertFalse(self.ui.inflight)

    def test_missing_skip_option_prevents_sortie(self):
        with self.assertRaisesRegex(Stop, "跳过对抗赛"):
            fight(self.ui, self.args)
        self.ui.confirm.assert_called_once_with("arena_opponent", (641, 572))

    def test_timer_and_description(self):
        self.ui.has.side_effect = None
        self.ui.has.return_value = False
        self.ui.read.side_effect = ["--:--", "00:00", "00:23", "00:60", "??"]
        self.assertEqual([cooldown_seconds(self.ui, None) for _ in range(5)], [0, 0, 23, None, None])
        self.assertIn("签到＋邮件", describe_steps(STEPS))
        self.assertTrue(describe_steps(STEPS).endswith("工作任务全部领取"))
        self.assertEqual(describe_steps(STEPS[:1]), "战术对抗赛")
        self.assertEqual(describe_steps([STEPS[0], STEPS[6]], event_cap=0), "战术对抗赛 → 活动扫荡")

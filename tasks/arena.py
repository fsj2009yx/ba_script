"""每次结算先核对扣票，再决定留在竞技场还是让出冷却时间。"""

import re
import time
from dataclasses import dataclass

from core.common import LOG, Stop
from services.popup import ARENA_RESULT_BUTTONS

TICKETS = (151, 476, 194, 501)
TIMER = (144, 514, 206, 540)


@dataclass
class ArenaSession:
    """仅在一次日常运行内共享，重新启动时以游戏里的实际票数为准。"""

    tickets: int | None = None
    battles: int = 0
    breaks: int = 0
    waited: float = 0.0


@dataclass(frozen=True)
class ArenaPause:
    remaining: int


def cooldown_seconds(ui, frame):
    if ui.has(frame, "arena_ready"):
        return 0
    raw = ui.read(frame, TIMER)
    if raw == "--:--":
        return 0
    match = re.fullmatch(r"([0-9]{1,2}):([0-5][0-9])", raw)
    if match:
        return 60 * int(match[1]) + int(match[2])
    return None


def arena_ready(ui, frame, session):
    started = ui.client.active_time()
    try:
        while ui.client.active_time() - started < 55:
            if cooldown_seconds(ui, frame) == 0:
                return
            time.sleep(0.9)
            _, frame = ui.wait("arena", timeout=15)
        raise Stop("竞技场等待时间超出 55 秒。")
    finally:
        session.waited += ui.client.active_time() - started


def collect_prizes(ui):
    for prize in ("arena_time", "arena_daily"):
        _, frame = ui.wait("arena", timeout=20)
        if ui.has(frame, prize):
            ui.press(frame, prize)
            ui.wait("reward", timeout=18, dismiss=False)
            ui.wait("arena", timeout=20)


def fight(ui, args):
    """对手排名变化时重新选择，不记作一次战斗。"""
    ui.travel("arena", (739, 230 + 159 * (args.arena_row - 1)), "arena_opponent")
    ui.confirm("arena_opponent", (641, 572))
    _, frame = ui.wait("arena_party", timeout=20)
    if not ui.has(frame, "arena_skip"):
        if not ui.has(frame, "arena_skip_label"):
            raise Stop("无法识别竞技场跳过对抗赛选项。")
        ui.press(frame, "arena_skip_label", (1126, 604))
        ui.wait("arena_skip")
    ui.inflight = True
    ui.confirm("arena_sortie", (1168, 670))
    state, frame = ui.wait(*ARENA_RESULT_BUTTONS, "arena_changed", timeout=40)
    if state == "arena_changed":
        ui.inflight = False
        ui.accept(frame, state, (640, 505))
        return False
    ui.accept(frame, state, ARENA_RESULT_BUTTONS[state])
    return True


def can_interleave(ui, frame, next_task, *, after_battle):
    if not next_task:
        return False
    seconds = cooldown_seconds(ui, frame)
    if seconds is None:
        # 只有已确认扣票时，才允许在读不到倒计时的情况下安排一次穿插。
        return after_battle
    # 根据已有日志，往返大厅并核对票数约 12 秒，直接在业务区切换约 6 秒。
    return seconds > (6 if next_task == "bounty" else 12)


def arena(ui, args, *, session=None, next_task=None):
    session = session or ArenaSession()
    first = session.tickets is None
    ui.open_campaign()
    ui.route("arena.open")
    if first:
        collect_prizes(ui)
    _, frame = ui.wait("arena")
    tickets = ui.remaining(frame, "arena", TICKETS)
    if not first and tickets != session.tickets:
        raise Stop(f"重返竞技场时票券变化异常，预期 {session.tickets}，实际 {tickets}。")
    session.tickets = tickets
    changes = 0
    # 首次进入时也可能正在冷却。重返后必须先等到可挑战，避免反复进出。
    pause = first and tickets and can_interleave(ui, frame, next_task, after_battle=False)
    while tickets and not pause:
        arena_ready(ui, frame, session)
        settled = fight(ui, args)
        _, frame = ui.wait("arena", timeout=18)
        if not settled:
            changes += 1
            if changes > 6:
                raise Stop("竞技场对手排名连续变化。")
            continue
        remaining = ui.remaining(frame, "arena", TICKETS)
        if remaining != tickets - 1:
            raise Stop(f"竞技场票券变化异常 {tickets} → {remaining}")
        LOG.info("竞技场票券 %d → %d。", tickets, remaining)
        session.tickets = tickets = remaining
        session.battles += 1
        ui.inflight = False
        changes = 0
        pause = tickets and can_interleave(ui, frame, next_task, after_battle=True)

    if pause and next_task == "bounty":
        ui.back_to_campaign("arena")
    else:
        ui.lobby("arena")
    if pause:
        session.breaks += 1
        return ArenaPause(tickets)

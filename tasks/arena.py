import time

from core.common import LOG, Stop
from services.popup import ARENA_RESULT_BUTTONS


def arena_ready(ui):
    deadline = ui.client.active_time() + 55
    while ui.client.active_time() < deadline:
        _, frame = ui.wait("arena", timeout=15)
        if ui.has(frame, "arena_ready"):
            return frame
        cooldown = ui.read(frame, (144, 514, 206, 540))
        if cooldown in {"--:--", "00:00"}:
            return frame
        time.sleep(0.9)
    raise Stop("竞技场等待时间超出 55 秒。")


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


def arena(ui, args):
    ui.route("common.campaign")
    ui.route("arena.open")
    collect_prizes(ui)
    _, frame = ui.wait("arena")
    tickets = ui.remaining(frame, "arena", (151, 476, 194, 501))
    changes = 0
    while tickets:
        arena_ready(ui)
        if not fight(ui, args):
            changes += 1
            if changes > 6:
                raise Stop("竞技场对手排名连续变化。")
            continue
        _, frame = ui.wait("arena", timeout=18)
        remaining = ui.remaining(frame, "arena", (151, 476, 194, 501))
        if remaining != tickets - 1:
            raise Stop(f"竞技场票券变化异常 {tickets} → {remaining}")
        LOG.info("竞技场票券 %d → %d。", tickets, remaining)
        tickets = remaining
        ui.inflight = False
        changes = 0
    ui.lobby("arena")

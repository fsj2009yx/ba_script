import re
import time

import cv2

from core.common import LOG, Stop
from core.ocr import crop
from strategies.weighted import weighted_sweep_share

from .stamina import projected_cost, wait_ap


def sweep_amount(ui, frame):
    left, top, right, bottom = 904, 284, 966, 318
    label = crop(frame.pixels, (left, top, right, bottom))
    foreground = cv2.inRange(label, (180, 180, 180), (255, 255, 255))
    x, _, width, _ = cv2.boundingRect(foreground)
    if not width:
        raise Stop("扫荡次数栏尚未显示数字。")
    return ui.number(frame, (left + max(0, x - 8), top, min(right, left + x + width + 8), bottom))


def wait_sweep_amount(ui, detail, expected, timeout=4):
    deadline = ui.client.active_time() + timeout
    observed = "未读到"
    while ui.client.active_time() < deadline:
        frame = ui.client.frame()
        if ui.has(frame, detail):
            try:
                observed = sweep_amount(ui, frame)
            except Stop as error:
                observed = str(error)
            if observed == expected:
                return
        time.sleep(0.16)
    raise Stop(f"扫荡次数未更新到 {expected}，最后读到 {observed}。")


def finish_sweep(ui, detail):
    deadline = ui.client.active_time() + 90
    observed = False
    next_input = 0
    previous = None
    repeats = 0
    while ui.client.active_time() < deadline:
        frame = ui.client.frame()
        if observed and ui.has(frame, detail):
            return frame
        if ui.client.active_time() >= next_input:
            for state in ("sweep_dimmed", "sweep_done", "sweep_done_first", "sweep_skip"):
                if ui.has(frame, state):
                    repeats = repeats + 1 if state == previous else 0
                    previous = state
                    if state == "sweep_dimmed":
                        ui.key(frame, state, "Esc", pause=0.15)
                    elif repeats < 2:
                        ui.key(frame, state, "Enter", pause=0.15)
                    else:
                        ui.accept(frame, state, ui.anchors[state].center, pause=0.15)
                    observed = True
                    next_input = ui.client.active_time() + 0.7
                    break
            else:
                if ui.has(frame, "sweep_title"):
                    observed = True
        time.sleep(0.23)
    raise Stop("未识别到扫荡完成界面。请先检查票券或体力余额再重试。")


def submit_sweep(ui, frame, amount, resource, cost):
    line = ui.read(frame, (379, 305, 901, 365), confidence=0.71)
    pattern = rf"{resource}[xX×](\d+)进行(\d+)次扫荡"
    checked = re.search(pattern, line)
    if not checked or tuple(map(int, checked.groups())) != (cost, amount):
        raise Stop(f"扫荡确认内容与预期不一致 {line!r}，预期 {resource} {cost}、{amount} 次。")
    ui.accept(frame, "sweep_confirm", (765, 503))
    LOG.info("已提交扫荡，等待结算。%s ×%d，%d 次。", resource, cost, amount)


def confirm_sweep(ui, detail, amount, resource, cost):
    ui.confirm("sweep_start", (934, 404), key="F")
    _, frame = ui.wait("sweep_confirm")
    submit_sweep(ui, frame, amount, resource, cost)
    return finish_sweep(ui, detail)


def set_sweeps(ui, detail, count, available_count):
    _, frame = ui.wait(detail)
    current = sweep_amount(ui, frame)
    if current == count:
        return
    if count == available_count:
        ui.press(frame, detail, (1083, 302))
        _, frame = ui.wait(detail)
        current = sweep_amount(ui, frame)
        if 1 <= current <= count:
            return
        raise Stop(f"最大扫荡次数异常 {current}，可用 {count}。")
    if current > count:
        ui.press(frame, detail, (791, 302))
        wait_sweep_amount(ui, detail, 1)
        current = 1
    for _ in range(max(0, count - current)):
        _, frame = ui.wait(detail)
        ui.press(frame, detail, (1015, 301), pause=0.13)


def sweep_ap_stage(ui, args, detail, mode, stage, cap=None, *, weights=()):
    total = 0
    cost = None
    while cap is None or total < cap:
        frame, ap, limit = wait_ap(ui, detail)
        count = sweep_amount(ui, frame)
        if count == 0:
            LOG.info("%s第 %02d 关当前可扫荡 0 次，余 %d 行动点。", mode, stage, ap)
            break
        if not ui.has(frame, "sweep_start"):
            ui.wait("sweep_start", timeout=6)
        if count != 1:
            ui.press(frame, detail, (791, 302))
            wait_sweep_amount(ui, detail, 1)
            frame, ap, limit = wait_ap(ui, detail)
        cost = projected_cost(ui, frame, ap)
        available_count = max(0, (ap - args.reserve_ap) // cost)
        if weights:
            budget = available_count if cap is None else min(available_count, cap)
            cap = weighted_sweep_share(budget, weights)
            weights = ()
        selected = available_count if cap is None else min(available_count, cap - total)
        if selected <= 0:
            LOG.info("%s单次消耗 %d，余 %d 行动点，预留 %d。", mode, cost, ap, args.reserve_ap)
            break
        set_sweeps(ui, detail, selected, ap // cost)
        _, frame = ui.wait(detail)
        amount = sweep_amount(ui, frame)
        if not 0 < amount <= selected:
            raise Stop(f"扫荡次数 {amount} 超出 {selected} 次预算。")
        confirm_sweep(ui, detail, amount, "行动点", amount * cost)
        _, remaining, new_limit = wait_ap(ui, detail)
        if new_limit != limit or remaining not in (ap - amount * cost, ap - amount * cost + 1):
            raise Stop(f"{mode}扫荡后行动点异常 {ap} → {remaining}")
        LOG.info("%s第 %02d 关 ×%d，行动点 %d → %d。", mode, stage, amount, ap, remaining)
        total += amount
        if remaining - args.reserve_ap < cost:
            break
    LOG.info("%s第 %02d 关合计扫荡 %d 次。", mode, stage, total)
    return total, cost

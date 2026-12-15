import re

import cv2
import numpy as np

from core.common import LOG, ScreenTimeout, Stop
from core.ocr import crop
from services.rewards import claim_rewards, read_pyroxene
from services.stamina import AP_HOME, wait_ap

PROGRESS_BOX = (809, 645, 856, 670)
MILESTONE_BOX = (945, 651, 1007, 683)
DAILY_PYROXENE = 20


def yellow_button(frame):
    area = crop(frame.pixels, (925, 643, 1024, 693))
    yellow = cv2.inRange(cv2.cvtColor(area, cv2.COLOR_BGR2HSV), (15, 100, 170), (38, 255, 255))
    return np.mean(yellow > 0) > 0.38


def milestone_status(ui, frame):
    label = ui.read(frame, MILESTONE_BOX)
    if label == "完成" or ui.has(frame, "milestone_done"):
        return "完成"
    return label


def verify_pyroxene(ui, before):
    deadline = ui.client.active_time() + 16
    previous = last = None
    label = ""
    while (remaining := deadline - ui.client.active_time()) > 0:
        try:
            _, frame = ui.wait("daily", timeout=remaining)
        except ScreenTimeout:
            break
        label = milestone_status(ui, frame)
        balance = read_pyroxene(ui, frame)
        if balance is not None:
            last = balance
        if label == "完成" and balance == before + DAILY_PYROXENE and previous == balance:
            LOG.info("每日进度奖励已核验，青辉石 %d → %d（+%d）。", before, balance, DAILY_PYROXENE)
            return frame
        previous = balance if label == "完成" else None
    raise Stop(
        f"每日奖励已点击，未能核验青辉石 +{DAILY_PYROXENE}。领取前 {before}，"
        f"最后读到 {last if last is not None else '未知'}，按钮 {label or '未知'}。本轮不重复点击。"
    )


def claim_milestone(ui):
    """等一键领取后的进度和余额稳定，避免把其它任务的奖励计入每日里程碑。"""
    deadline = ui.client.active_time() + 12
    previous = None
    incomplete = 0
    progress = label = ""
    while (remaining := deadline - ui.client.active_time()) >= 1:
        _, frame = ui.wait("daily", timeout=remaining)
        if ui.has(frame, "daily_claim"):
            raise Stop("工作任务仍显示可一键领取。")
        progress = ui.read(frame, PROGRESS_BOX)
        label = milestone_status(ui, frame)
        if label == "完成":
            LOG.info("每日进度奖励此前已完成，本轮未领取，不计算余额增量。")
            return progress, label
        yellow = yellow_button(frame)
        if progress == "8/8" and label in ("领取", "") and yellow:
            balance = read_pyroxene(ui, frame)
            if balance is not None and balance == previous:
                LOG.info(
                    "每日进度 8/8，领取前青辉石 %d，预期到账后 %d。", balance, balance + DAILY_PYROXENE
                )
                # 调度器在提交后不重试任务，避免核验超时后误报成功或重复点击。
                ui.inflight = True
                ui.route("missions.milestone", fallback=not label)
                frame = verify_pyroxene(ui, balance)
                ui.inflight = False
                if ui.has(frame, "daily_claim"):
                    raise Stop("工作任务仍显示可一键领取。")
                return progress, "完成"
            previous = balance
        else:
            previous = None
        if re.fullmatch(r"[0-7]/8", progress) and not yellow and label != "领取":
            incomplete += 1
        else:
            incomplete = 0
    if incomplete >= 2:
        LOG.info("每日进度 %s，未达到领取条件。", progress)
        return progress, label
    raise Stop(f"未能确认每日进度、领取按钮或稳定的青辉石余额，未点击。进度 {progress!r}，按钮 {label!r}。")


def daily(ui, args):
    ui.route("missions.open")
    state, _ = ui.wait("daily", "companion_prompt", timeout=16)
    if state == "companion_prompt":
        ui.home()
        ui.route("missions.open")
    ui.click("daily", (576, 110))
    claimed = claim_rewards(ui, "daily", "daily_claim", (1150, 668))
    progress, milestone = claim_milestone(ui)
    LOG.info(
        "工作任务一键领取 %d 轮。每日进度 %s，里程碑 %s。",
        claimed,
        progress or "未读到",
        milestone or "未读到",
    )
    ui.lobby("daily")
    try:
        _, ap, _ = wait_ap(ui, "home", AP_HOME, timeout=3)
        LOG.info("工作任务奖励领取后剩余 %d 行动点。", ap)
    except Stop as exc:
        LOG.warning("任务已领取，未能读取体力汇总 %s", exc)

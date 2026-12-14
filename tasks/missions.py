import cv2
import numpy as np

from core.common import LOG, Stop
from core.ocr import crop
from services.rewards import claim_rewards
from services.stamina import AP_HOME, wait_ap


def daily(ui, args):
    ui.route("missions.open")
    state, _ = ui.wait("daily", "companion_prompt", timeout=16)
    if state == "companion_prompt":
        ui.home()
        ui.route("missions.open")
    ui.click("daily", (576, 110))
    claimed = claim_rewards(ui, "daily", "daily_claim", (1150, 668))
    _, frame = ui.wait("daily")
    button_area = crop(frame.pixels, (925, 643, 1024, 693))
    yellow = cv2.inRange(cv2.cvtColor(button_area, cv2.COLOR_BGR2HSV),
                         (15, 100, 170), (38, 255, 255))
    milestone = ui.read(frame, (945, 651, 1007, 683))
    if np.mean(yellow > 0) > 0.38 and milestone in ("领取", ""):
        ui.route("missions.milestone", fallback=not milestone)
        deadline = ui.client.active_time() + 16
        while ui.client.active_time() < deadline:
            _, frame = ui.wait("daily", timeout=12)
            if (ui.read(frame, (945, 651, 1007, 683)) == "完成"
                    or ui.has(frame, "milestone_done")):
                LOG.info("每日进度奖励显示完成。")
                break
        else:
            raise Stop("未能核对每日进度奖励的领取状态。")
    if ui.has(frame, "daily_claim"):
        raise Stop("工作任务仍显示可一键领取。")
    progress = ui.read(frame, (809, 645, 856, 670))
    milestone = ui.read(frame, (945, 651, 1007, 683))
    LOG.info("工作任务一键领取 %d 轮。每日进度 %s，里程碑 %s。",
             claimed, progress or "未读到", milestone or "未读到")
    ui.lobby("daily")
    try:
        _, ap, _ = wait_ap(ui, "home", AP_HOME, timeout=3)
        LOG.info("工作任务奖励领取后剩余 %d 行动点。", ap)
    except Stop as exc:
        LOG.warning("任务已领取，未能读取体力汇总 %s", exc)

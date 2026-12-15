import re

from core.common import Stop


def claim_rewards(ui, page, button, point):
    for claimed in range(8):
        _, frame = ui.wait(page, timeout=18)
        if not ui.has(frame, button):
            return claimed
        ui.accept(frame, button, point)
        ui.wait("reward", timeout=16, dismiss=False)
        ui.wait(page, timeout=20)
    raise Stop(f"{page} 的领取按钮连续出现。")


# 工作任务页顶部的青辉石余额。左边是图标，右边是购买按钮。
PYROXENE_BOX = (930, 8, 1069, 37)
BALANCE_PATTERN = r"(?:[0-9]{1,9}|[0-9]{1,3}(?:[,，][0-9]{3}){1,2})"


def read_pyroxene(ui, frame):
    raw = ui.numeric_text(frame, PYROXENE_BOX, BALANCE_PATTERN, confidence=0.85)
    if not re.fullmatch(BALANCE_PATTERN, raw):
        return None
    return int(raw.replace(",", "").replace("，", ""))

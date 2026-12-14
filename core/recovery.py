"""只在明确识别出的页面上按 Esc。加载、未知弹窗和失焦不发送输入。"""

from .common import LOG, Stop
from .config import RECOVERY

HOME_STATES = ("home", "companion_prompt", "companion")

# 先匹配遮罩内的详情和弹窗，再匹配底层页面。
BACK_STATES = (
    "sweep_confirm",
    "sweep_dimmed",
    "arena_opponent",
    "arena_party",
    "schedule_room",
    "schedule_all",
    "schedule_map",
    "cafe_income",
    "event_detail",
    "defense_detail",
    "bounty_detail",
    "event_quests",
    "defense_list",
    "bounty_list",
    "signin_special",
    "signin",
    "mail",
    "cafe",
    "schedule",
    "bounty",
    "arena",
    "event",
    "commission",
    "daily",
    "campaign",
)


def recover_home(ui):
    previous, repeats = None, 0
    for _ in range(9):
        state, frame = ui.wait(*HOME_STATES, *BACK_STATES, timeout=RECOVERY.loading_timeout)
        if state in HOME_STATES:
            ui.home()
            LOG.info("已恢复到大厅。")
            return
        repeats = repeats + 1 if previous == state else 1
        if repeats > RECOVERY.max_same_screen_actions:
            raise Stop(f"返回大厅时连续停留在 {state}，停止输入。")
        previous = state
        ui.key(frame, state, "Esc", pause=1.0)
    raise Stop("未能返回大厅，停止输入。")

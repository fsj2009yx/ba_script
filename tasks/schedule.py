import re

from core.common import LOG, ScreenTimeout, Stop
from core.config import SCHEDULE_NAMES
from core.ocr import crop

SCHEDULE_ROOMS = (
    (292, 214),
    (635, 214),
    (973, 214),
    (292, 367),
    (635, 367),
    (973, 367),
    (292, 519),
    (635, 519),
    (973, 519),
)
SCHEDULE_LIST_TICKETS = (655, 139, 691, 164)


def open_schedule_location(ui, frame, location):
    name = SCHEDULE_NAMES[location - 1]
    # 首页可见前五处，其余从底部向上找。滚轮只负责翻页，点击位置来自本帧标题。
    scrolls = (18,) if location <= 5 else (-18, 3, 3, 3, 3)
    for ticks in scrolls:
        ui.scroll(frame, "schedule", (890, 400), ticks)
        _, frame = ui.wait("schedule")
        titles = crop(frame.pixels, (722, 135, 925, 678))
        labels, _ = ui.ocr(titles, use_det=True, use_cls=False)
        for quad, text, confidence in labels or ():
            # D.U. 的标点和空格可能被识别成全角字符。
            label = re.sub(r"[\s.。．]", "", text).upper()
            if confidence < 0.8 or label != name.replace(".", ""):
                continue
            y = 135 + round(sum(point[1] for point in quad) / len(quad))
            if 148 <= y <= 650:
                ui.press(frame, "schedule", (890, y + 24))
                return
    raise Stop(f"日程未能定位第 {location} 处「{name}」，停止选点。")


def open_schedule_room(ui, frame, point, remaining):
    for _ in range(2):
        ui.press(frame, "schedule_all", point)
        try:
            return ui.wait("schedule_room", timeout=3)[1]
        except ScreenTimeout:
            state, frame = ui.wait("schedule_room", "schedule_all", timeout=5)
            if state == "schedule_room":
                return frame
            tickets, _ = ui.ratio(frame, SCHEDULE_LIST_TICKETS)
            if tickets != remaining:
                raise Stop(f"点击日程房间后券数意外变化 {remaining} → {tickets}。")
    LOG.info("日程房间 (%d, %d) 未打开，券数仍为 %d，跳到下一间。", *point, remaining)
    return None


def schedule(ui, args):
    ui.route("schedule.open")
    _, frame = ui.wait("schedule")
    remaining = ui.remaining(frame, "schedule", (151, 89, 194, 116))
    if not remaining:
        ui.lobby("schedule")
        return "日程券已清零"
    initial = remaining
    for location in args.schedule_locations:
        if remaining == 0:
            break
        LOG.info("日程选择第 %d 处「%s」，剩余 %d 张券。", location, SCHEDULE_NAMES[location - 1], remaining)
        open_schedule_location(ui, frame, location)
        ui.confirm("schedule_map", (1165, 666))
        for x, y in SCHEDULE_ROOMS:
            if remaining == 0:
                break
            _, frame = ui.wait("schedule_all")
            card_header = crop(frame.pixels, (x + 83, y - 12, x + 146, y + 15))
            if card_header.mean() < 235:
                continue
            frame = open_schedule_room(ui, frame, (x, y), remaining)
            if frame is None:
                continue
            if not ui.has(frame, "schedule_run"):
                ui.travel("schedule_room", (964, 115), "schedule_all", back=True)
                continue
            ui.inflight = True
            ui.accept(frame, "schedule_run", (639, 549))
            ui.confirm("schedule_result", (641, 556), timeout=20, pause=0.65)
            _, frame = ui.wait("schedule_all")
            tickets, _ = ui.ratio(frame, SCHEDULE_LIST_TICKETS)
            if tickets != remaining - 1:
                raise Stop(f"日程券变化异常 {remaining} → {tickets}")
            remaining = tickets
            ui.inflight = False
        ui.travel("schedule_all", (1138, 100), "schedule_map", back=True)
        frame = ui.travel("schedule_map", (55, 35), "schedule", back=True)
    ui.lobby("schedule")
    if remaining:
        reason = f"指定地点已尝试完毕，保留 {remaining} 张日程券"
        LOG.info("%s。", reason)
        return reason if remaining == initial else None
    LOG.info("日程券清零。")

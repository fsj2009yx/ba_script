from core.common import LOG, ScreenTimeout, Stop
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
    for location in (1, 0, 2, 3, 4):
        if remaining == 0:
            break
        ui.click("schedule", (890, 185 + 106 * location))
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
        ui.travel("schedule_map", (55, 35), "schedule", back=True)
    if remaining:
        raise Stop(f"可操作日程用尽，剩余 {remaining} 张日程券。")
    LOG.info("日程券清零。")
    ui.lobby("schedule")

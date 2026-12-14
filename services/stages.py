import re
import time

import cv2

from core.common import ScreenTimeout, Stop
from core.ocr import crop

DETAIL_STAGE_NUMBER = (141, 196, 188, 235)


def starred_rows(ui, frame):
    left, right = 681, 758
    rows = []
    bottom = 686
    while bottom > 165:
        stars = ui.locate(frame, "three_stars", (left, max(145, bottom - 43), right, bottom))
        if stars:
            x, y = stars
            stage = ui.read(frame, (x - 24, y - 40, x + 24, y - 11))
            if re.fullmatch(r"\d{1,2}", stage):
                rows.append((int(stage), (1124, y - 16)))
            bottom = y - 21
        else:
            bottom -= 16
    return rows


def highest_starred(ui, frame, list_state):
    rows = starred_rows(ui, frame)
    if not rows:
        raise Stop(f"{list_state} 的可见列表中没有找到三星关卡。")
    return max(rows)


def choose_stage(ui, state, requested=0):
    _, frame = ui.wait(state)
    ui.scroll(frame, state, (984, 469), -18)
    for _ in range(8):
        _, frame = ui.wait(state)
        rows = ([(stage, (1124, y)) for y, stage in read_event_rows(ui, frame)]
                if state == "event_quests" else starred_rows(ui, frame))
        choices = [row for row in rows if not requested or row[0] == requested]
        if choices:
            return max(choices), frame
        ui.scroll(frame, state, (984, 469), 3)
    return None, frame


def read_event_rows(ui, frame):
    left, top, right, bottom = (707, 145, 756, 682)
    column = crop(frame.pixels, (left, top, right, bottom))
    enlarged = cv2.resize(column, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    labels, _ = ui.ocr(enlarged, use_det=True, use_cls=False)
    return sorted(
        (top + round(max(point[1] for point in quad) / 3), int(label.strip()))
        for quad, label, score in (labels or [])
        if score >= 0.8 and re.fullmatch(r"\d{1,2}", label.strip())
    )


def wait_stage(ui, detail, target):
    deadline = ui.client.active_time() + 5
    actual = "未读到"
    while ui.client.active_time() < deadline:
        frame = ui.client.frame()
        if ui.has(frame, detail):
            try:
                actual = ui.number(frame, DETAIL_STAGE_NUMBER)
            except Stop:
                pass
            if actual == target:
                return
        time.sleep(0.18)
    raise ScreenTimeout(f"关卡未切换到第 {target:02d} 关，最后读到 {actual}。")

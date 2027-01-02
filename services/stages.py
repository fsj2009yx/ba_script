import re
import time

import cv2

from core.common import ScreenTimeout, Stop
from core.ocr import crop

DETAIL_STAGE_NUMBER = (141, 196, 188, 235)
EVENT_TEMPLATE_STAGES = (10, 11, 12)


def starred_rows(ui, frame, state):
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
            else:
                # 只有已校准的第十关、同一行存在三星且关卡详情再次核对时才允许兜底。
                route = state.removesuffix("_list") + ".highest"
                point = ui.routes.point(route)
                if abs(point[1] - (y - 16)) <= 4:
                    ui.note_fallback(route)
                    rows.append((10, point))
            bottom = y - 21
        else:
            bottom -= 16
    return rows


def highest_starred(ui, frame, list_state):
    rows = starred_rows(ui, frame, list_state)
    if not rows:
        raise Stop(f"{list_state} 的可见列表中没有找到三星关卡。")
    return max(rows)


def choose_stage(ui, state, requested=0):
    _, frame = ui.wait(state)
    ui.scroll(frame, state, (984, 469), -18)
    previous = None
    for _ in range(99 if state == "event_quests" else 8):
        _, frame = ui.wait(state)
        if state == "event_quests":
            entries = read_event_rows(ui, frame, requested=requested)
            rows = [(stage, (1124, y)) for y, stage in entries]
            if rows == previous:
                break  # 已到列表顶部或滚动无效
            previous = rows
        else:
            rows = starred_rows(ui, frame, state)
        choices = [row for row in rows if not requested or row[0] == requested]
        if choices:
            return max(choices), frame
        ui.scroll(frame, state, (984, 469), 3)
    return None, frame


def event_row_matches(ui, frame, stage):
    """模板和校准路径都存在时，才能使用预设坐标。"""
    row = f"row_{stage}"
    return row in ui.anchors and f"event.{stage}" in ui.routes.paths and ui.has(frame, row)


def read_event_rows(ui, frame, *, requested=0):
    # 三个模板都匹配时，屏幕上还可能显示第 9 关。找其他关号须读取整列。
    if (not requested or requested in EVENT_TEMPLATE_STAGES) and all(
        event_row_matches(ui, frame, n) for n in EVENT_TEMPLATE_STAGES
    ):
        # 同一张图上三个独立数字模板均吻合，可省去整列文本检测。
        entries = []
        for n in EVENT_TEMPLATE_STAGES:
            _, y = ui.routes.point(f"event.{n}")
            raw = ui.read(frame, (707, y - 31, 756, y + 2))
            if raw != str(n):
                ui.note_fallback(f"event.{n} 行号模板")
            entries.append((y, n))
        return entries
    left, top, right, bottom = (707, 145, 756, 682)
    column = crop(frame.pixels, (left, top, right, bottom))
    enlarged = cv2.resize(column, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    labels, _ = ui.ocr(enlarged, use_det=True, use_cls=False)
    return sorted(
        (top + round(max(point[1] for point in quad) / 3), int(label.strip()))
        for quad, label, score in (labels or [])
        if score >= 0.8 and re.fullmatch(r"\d{1,2}", label.strip())
    )


def detail_number(ui, frame):
    try:
        value = ui.number(frame, DETAIL_STAGE_NUMBER)
    except Stop:
        value = None
    matches = [n for n in EVENT_TEMPLATE_STAGES if ui.has(frame, f"detail_{n}")]
    if not matches and ui.has(frame, "bounty_ten"):
        matches = [10]
    if len(matches) == 1:
        if value is None:
            ui.note_fallback(f"关卡详情 {matches[0]} 数字模板")
            return matches[0]
        if value != matches[0]:
            raise Stop("关卡号 OCR 与详情模板不一致。")
    if value is None:
        raise Stop("无法确认关卡编号。")
    return value


def wait_stage(ui, detail, target):
    deadline = ui.client.active_time() + 5
    reason = f"未识别到详情页 {detail}。"
    while ui.client.active_time() < deadline:
        frame = ui.client.frame()
        if ui.has(frame, detail):
            try:
                actual = detail_number(ui, frame)
            except Stop as exc:
                reason = str(exc)
            else:
                if actual == target:
                    return
                reason = f"最后读到第 {actual:02d} 关。"
        time.sleep(0.18)
    raise ScreenTimeout(f"未能确认第 {target:02d} 关，{reason}")

import time

import cv2

from core.common import LOG


def cafe_candidates(frame):
    hsv = cv2.cvtColor(frame.pixels, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (19, 190, 231), (33, 255, 255))
    mask[:137] = 0
    mask[630:] = 0
    mask[:, :103] = 0
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    rays = []
    for contour in contours:
        x, y, width, height = cv2.boundingRect(contour)
        if 16 < width < 52 and 5 < height < 28 and 50 < cv2.contourArea(contour) < 430:
            rays.append((x + width / 2, y + height / 2, width, height))

    for x, y, width, height in rays:
        if width < 24 or width < 2 * height:
            continue
        upper = any(1 < rx - x < 27 and 10 < y - ry < 26 for rx, ry, _, _ in rays)
        lower = any(0 < rx - x < 26 and 10 < ry - y < 31 for rx, ry, _, _ in rays)
        if upper and lower:
            point = (min(1271, round(x + 47)), round(y + 17))
            if point[1] < 583 or point[0] < 737 or point[0] > 936:
                yield point


def cafe_room(ui):
    state, frame = ui.wait("cafe_visitors_ready", "cafe", timeout=20)
    if state == "cafe_visitors_ready":
        ui.accept(frame, state, (641, 457))
        return ui.wait("cafe", timeout=15)[1]
    return frame


def cafe_bond(ui):
    empty_samples = 0
    for _ in range(30):
        _, frame = ui.wait("cafe", timeout=16)
        point = next(cafe_candidates(frame), None)
        if point:
            empty_samples = 0
            ui.press(frame, "cafe", point, pause=0.8)
        else:
            empty_samples += 1
            if empty_samples == 4:
                return
            time.sleep(0.55)
    LOG.warning("咖啡厅检测到持续出现的高亮，请检查遗漏的好感互动。")


def cafe(ui, args):
    ui.start((101, 652))
    frame = cafe_room(ui)
    ui.press(frame, "cafe", (1180, 655))
    _, frame = ui.wait("cafe_income")
    if ui.has(frame, "cafe_claim"):
        ui.accept(frame, "cafe_claim", (640, 528))
        ui.wait("cafe_income", timeout=18)
    ui.travel("cafe_income", (982, 148), "cafe", back=True)
    cafe_bond(ui)
    ui.click("cafe", (132, 103), pause=1.1)
    cafe_room(ui)
    cafe_bond(ui)
    ui.lobby("cafe")

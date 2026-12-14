"""蔚蓝档案 Windows 客户端日常，适用于简体中文界面。

在游戏大厅启动。--dry-run 检查界面和执行顺序，--only 用于选跑模块。
签到、邮件、咖啡厅先处理资源入账，日程与两类挑战分别清票。
启动时选择活动倒数三关各扫荡四次，或按 1:1:2 优先分配体力，余量用于最高三星据点防御。
扫荡用 F 打开确认，Enter 确认与结算，Esc 返回，活动详情可用左方向键切关。
工作任务的领取放在最后。
界面模板和匹配区域位于同目录的 ba_ui.npz。
"""

from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
from pathlib import Path
import re
import sys
import time
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageGrab
from rapidocr_onnxruntime import RapidOCR
import win32con
import win32gui
import win32process

WIDTH, HEIGHT = 1280, 720
ROOT = Path(__file__).resolve().parent
WINDOW_NAMES = ("ブルーアーカイブ", "Blue Archive", "蔚蓝档案")
VIRTUAL_KEYS = {
    "Enter": win32con.VK_RETURN, "F": ord("F"), "Esc": win32con.VK_ESCAPE,
    "Left": win32con.VK_LEFT,
}
KEY_HINTS = {"Enter": "enter_hint", "F": "f_hint"}
EVENT_COUNTDOWN_BOX = (22, 92, 183, 125)
FOCUS_RECOVERY_SECONDS = 60
ARENA_RESULT_BUTTONS = {
    "arena_result": (644, 463),
    "arena_win": (644, 529),
    "arena_record": (642, 542),
}
HOME_STATES = ("home", "companion_prompt", "companion")
CAMPAIGN_PARENTS = {
    "bounty_list": "bounty",
    "bounty": "campaign",
    "arena": "campaign",
    "event_quests": "campaign",
    "defense_list": "commission",
    "commission": "campaign",
}
USER32 = ctypes.WinDLL("user32", use_last_error=True)
KERNEL32 = ctypes.windll.kernel32
KERNEL32.CreateMutexW.restype = ctypes.c_void_p
KERNEL32.CloseHandle.argtypes = [ctypes.c_void_p]
LOG = logging.getLogger("BA")


class Stop(RuntimeError):
    """界面异常或读数不确定时停止。"""


class FocusLost(Stop):
    """游戏不在前台，当前截图或输入已失效。"""


class ScreenTimeout(Stop):
    """前台画面持续未进入预期状态。"""


@dataclass(frozen=True)
class Frame:
    pixels: np.ndarray
    bounds: tuple[int, int, int, int]


@dataclass(frozen=True)
class Anchor:
    image: np.ndarray
    x: int
    y: int

    @property
    def center(self):
        height, width = self.image.shape[:2]
        return self.x + width // 2, self.y + height // 2


class Client:
    def __init__(self, title=None, *, focus_timeout=FOCUS_RECOVERY_SECONDS):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except OSError:
            USER32.SetProcessDPIAware()

        names = (title,) if title else WINDOW_NAMES
        exact = []
        partial = []

        def find(handle, _):
            caption = win32gui.GetWindowText(handle)
            if win32gui.IsWindowVisible(handle):
                if any(name.casefold() == caption.casefold() for name in names):
                    exact.append(handle)
                elif title and title.casefold() in caption.casefold():
                    partial.append(handle)

        win32gui.EnumWindows(find, None)
        windows = exact or partial
        if len(windows) != 1:
            raise Stop(f"找到 {len(windows)} 个游戏窗口。可用 --window 指定窗口标题。")
        self.handle = windows[0]
        self.pid = win32process.GetWindowThreadProcessId(self.handle)[1]
        self.last = None
        self.focus_timeout = focus_timeout
        self.paused_seconds = 0.0

    def active_time(self):
        return time.monotonic() - self.paused_seconds

    def wait_for_foreground(self, timeout):
        deadline = time.monotonic() + timeout
        while win32gui.GetForegroundWindow() != self.handle:
            if not win32gui.IsWindow(self.handle):
                raise Stop("游戏窗口已关闭。")
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.2)
        return True

    def focus(self, allow_switch=True):
        if allow_switch and win32gui.GetForegroundWindow() != self.handle:
            if win32gui.IsIconic(self.handle):
                win32gui.ShowWindow(self.handle, win32con.SW_RESTORE)
            try:
                win32gui.SetForegroundWindow(self.handle)
            except win32gui.error:
                pass
        if win32gui.GetForegroundWindow() == self.handle:
            return
        if not allow_switch:
            raise Stop("请把游戏窗口放在前台后运行检查。")
        LOG.info("请在 12 秒内切换到游戏窗口。")
        if not self.wait_for_foreground(12):
            raise Stop("游戏窗口未取得前台焦点。")

    def recover_focus(self):
        if not self.focus_timeout:
            raise FocusLost("游戏窗口失去前台焦点。")
        started = time.monotonic()
        LOG.warning("游戏失去焦点，已暂停输入。请在 %d 秒内切回游戏。", self.focus_timeout)
        if not self.wait_for_foreground(self.focus_timeout):
            raise Stop("等待游戏重新获得焦点超时。")
        self.paused_seconds += time.monotonic() - started
        LOG.info("游戏已回到前台，重新识别当前界面。")

    def bounds(self):
        if win32gui.GetForegroundWindow() != self.handle:
            raise FocusLost("游戏窗口失去前台焦点。")
        _, _, width, height = win32gui.GetClientRect(self.handle)
        if width < 960 or abs(width / max(1, height) - 16 / 9) > 0.04:
            raise Stop(f"需要至少 960 像素宽的 16:9 游戏画面，当前为 {width}×{height}。")
        left, top = win32gui.ClientToScreen(self.handle, (0, 0))
        return left, top, left + width, top + height

    def frame(self):
        for _ in range(3):
            try:
                bounds = self.bounds()
                screenshot = ImageGrab.grab(bbox=bounds, all_screens=True)
                if self.bounds() != bounds:
                    continue
            except FocusLost:
                self.recover_focus()
                continue
            pixels = cv2.cvtColor(
                np.asarray(screenshot.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)),
                cv2.COLOR_RGB2BGR,
            )
            self.last = Frame(pixels, bounds)
            return self.last
        raise Stop("焦点或窗口位置持续变化，无法取得稳定截图。")

    def key(self, frame, key):
        if self.bounds() != frame.bounds:
            raise Stop("检测后游戏窗口位置或大小发生变化。")
        virtual_key = VIRTUAL_KEYS[key]
        USER32.keybd_event(virtual_key, 0, 0, 0)
        try:
            time.sleep(0.065)
        finally:
            USER32.keybd_event(virtual_key, 0, win32con.KEYEVENTF_KEYUP, 0)

    def move_cursor(self, frame, point):
        x, y = point
        if not (0 <= x < WIDTH and 0 <= y < HEIGHT):
            raise Stop(f"坐标越界 {point}")
        left, top, right, bottom = frame.bounds
        physical = (left + round(x * (right - left) / WIDTH),
                    top + round(y * (bottom - top) / HEIGHT))
        for delay in (0, 0.15, 0.35):
            time.sleep(delay)
            if self.bounds() != frame.bounds:
                raise Stop("检测后游戏窗口位置或大小发生变化。")
            window = win32gui.WindowFromPoint(physical)
            if not window or win32process.GetWindowThreadProcessId(window)[1] != self.pid:
                raise Stop("操作位置被其他窗口遮挡。")
            ctypes.set_last_error(0)
            if USER32.SetCursorPos(*physical):
                return
            error = ctypes.get_last_error()
            LOG.warning("Windows 暂未移动鼠标到 (%d, %d)，错误码 %d。", *physical, error)
        raise Stop(f"无法移动到游戏位置 {point}，Windows 错误码 {error}。")

    def scroll(self, frame, point, ticks):
        self.move_cursor(frame, point)
        LOG.info("列表 → 滚轮 (%d, %d)，%+d 格", *point, ticks)
        USER32.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, ctypes.c_uint32(ticks * 120), 0)
        time.sleep(0.55)

    def click(self, frame, point):
        self.move_cursor(frame, point)
        USER32.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        try:
            time.sleep(0.065)
        finally:
            USER32.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def crop(image, box):
    x1, y1, x2, y2 = box
    return image[y1:y2, x1:x2]


class UI:
    overlays = {
        "reward": (640, 633),
        "bond_up": (640, 380),
        "location_up": (640, 632),
        "arena_record": ARENA_RESULT_BUTTONS["arena_record"],
    }

    def __init__(self, client):
        self.client = client
        self.anchors = {}
        with np.load(ROOT / "ba_ui.npz", allow_pickle=False) as bundle:
            for name, x, y in json.loads(str(bundle["metadata"])):
                self.anchors[name] = Anchor(bundle[name], x, y)
        self.ocr = RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)

    def locate(self, frame, name, box):
        anchor = self.anchors[name]
        area = crop(frame.pixels, box)
        height, width = anchor.image.shape[:2]
        if area.shape[0] < height or area.shape[1] < width:
            return None
        scores = cv2.matchTemplate(area, anchor.image, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < 0.83:
            return None
        candidate = area[y:y + height, x:x + width]
        color_tolerance = {"reward": 40, "enter_hint": 28, "f_hint": 28}.get(name, 17)
        if cv2.absdiff(candidate, anchor.image).mean() > color_tolerance:
            return None
        return (box[0] + x + width // 2, box[1] + y + height // 2)

    def has(self, frame, name):
        if name == "event_badge":
            return self.has(frame, "campaign") and self.read(
                frame, EVENT_COUNTDOWN_BOX
            ).startswith("距离结束还剩")
        anchor = self.anchors[name]
        height, width = anchor.image.shape[:2]
        x, y = anchor.x, anchor.y
        return self.locate(frame, name, (
            max(0, x - 3), max(0, y - 3),
            min(WIDTH, x + width + 3), min(HEIGHT, y + height + 3),
        )) is not None

    def wait(self, *states, timeout=12, dismiss=True, settle=0.38):
        deadline = self.client.active_time() + timeout
        last_state = None
        since = 0
        while self.client.active_time() < deadline:
            frame = self.client.frame()
            state = next((name for name in states if self.has(frame, name)), None)
            now = self.client.active_time()
            if state != last_state:
                last_state, since = state, now
            if state and now - since >= settle:
                return state, frame
            if state is None and dismiss:
                for overlay, point in self.overlays.items():
                    if self.has(frame, overlay):
                        if overlay == "arena_record":
                            self.accept(frame, overlay, point, pause=0.65)
                        else:
                            self.press(frame, overlay, point, pause=0.65)
                        break
            time.sleep(0.18)
        raise ScreenTimeout(f"等待界面超时 {' / '.join(states)}")

    def press(self, frame, anchor, point=None, pause=0.32):
        if not self.has(frame, anchor):
            raise Stop(f"点击前无法确认界面或按钮 {anchor}")
        point = point or self.anchors[anchor].center
        LOG.info("%s → 点击 (%d, %d)", anchor, *point)
        self.client.click(frame, point)
        time.sleep(pause)

    def accept(self, frame, anchor, point, pause=0.38, *, key="Enter"):
        if not self.has(frame, anchor):
            raise Stop(f"确认前无法识别按钮 {anchor}")
        x, y = point
        hint = KEY_HINTS[key]
        if self.locate(frame, hint, (
            max(0, x - 42), max(0, y - 4), min(WIDTH, x + 42), min(HEIGHT, y + 56)
        )):
            self.key(frame, anchor, key, pause=pause)
        else:
            self.press(frame, anchor, point, pause=pause)

    def key(self, frame, anchor, key, pause=0.38):
        if not self.has(frame, anchor):
            raise Stop(f"发送 {key} 前无法确认界面 {anchor}")
        LOG.info("%s → %s", anchor, key)
        self.client.key(frame, key)
        time.sleep(pause)

    def confirm(self, name, point, timeout=12, pause=0.38, *, key="Enter"):
        _, frame = self.wait(name, timeout=timeout)
        self.accept(frame, name, point, pause=pause, key=key)

    def click(self, name, point=None, timeout=12, pause=0.32):
        _, frame = self.wait(name, timeout=timeout)
        self.press(frame, name, point, pause=pause)

    def travel(self, origin, point, *destinations, back=False):
        """返回优先用 Esc，只有画面还停在原处时才改用点击。"""
        for attempt in range(3):
            _, frame = self.wait(origin)
            if back and attempt == 0:
                self.key(frame, origin, "Esc")
            else:
                self.press(frame, origin, point, pause=0.65)
            try:
                return self.wait(*destinations, timeout=4)[1]
            except ScreenTimeout:
                frame = self.client.frame()
                if not self.has(frame, origin):
                    return self.wait(*destinations, timeout=18)[1]
        raise Stop(f"导航未生效 {origin} → {' / '.join(destinations)}。")

    def start(self, link, point=None, destination=None):
        if point:
            self.travel("home", link, "campaign")
            self.travel("campaign", point, destination)
        else:
            self.click("home", link, pause=1.25)

    def home(self):
        for _ in range(4):
            state, frame = self.wait(*HOME_STATES, timeout=25)
            if state == "home":
                return frame
            if state == "companion_prompt":
                self.accept(frame, state, (641, 546))
            else:
                if self.has(frame, "companion_claim"):
                    self.accept(frame, "companion_claim", (1164, 622))
                self.travel("companion", (1237, 23), "home", "companion_prompt", back=True)
        raise Stop("返回大厅时重复进入同行实习。")

    def lobby(self, state):
        while state in CAMPAIGN_PARENTS:
            parent = CAMPAIGN_PARENTS[state]
            self.travel(state, (56, 36), parent, back=True)
            state = parent
        self.travel(state, (56, 36), *HOME_STATES, back=True)
        return self.home()

    def read(self, frame, box, confidence=0.78):
        area = crop(frame.pixels, box)
        area = cv2.resize(area, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        results, _ = self.ocr(area, use_det=False, use_cls=False, use_rec=True)
        if not results or results[0][1] < confidence:
            return ""
        return (
            re.sub(r"\s+", "", results[0][0])
            .replace("／", "/").replace("：", ":")
            .replace("，", ",").replace("－", "-")
        )

    def ratio(self, frame, box):
        raw = self.read(frame, box)
        numbers = re.fullmatch(r"(\d{1,4})/(\d{1,4})", raw)
        if not numbers:
            raise Stop(f"无法识别资源计数 {raw!r}，区域 {box}")
        current, limit = map(int, numbers.groups())
        if not 0 < limit <= 2000 or current < 0 or current > 2000:
            raise Stop(f"资源计数超出预期 {raw!r}")
        return current, limit

    def number(self, frame, box):
        raw = self.read(frame, box, confidence=0.72)
        if not re.fullmatch(r"\d{1,4}", raw):
            raise Stop(f"无法识别数字 {raw!r}，区域 {box}")
        return int(raw)


def signin(ui, args):
    ui.start((222, 135))
    frame = ui.travel("signin", (108, 215), "signin_special")
    if ui.has(frame, "signin_claim"):
        ui.accept(frame, "signin_claim", (1147, 674))
        ui.wait("signin_special")
    ui.lobby("signin_special")


def mail(ui, args):
    ui.start((1155, 36))
    for _ in range(3):
        _, frame = ui.wait("mail")
        remaining, _ = ui.ratio(frame, (1154, 61, 1240, 92))
        if remaining == 0:
            LOG.info("邮箱未领取邮件为 0。")
            ui.lobby("mail")
            return
        _, frame = ui.wait("mail_claim", timeout=10)
        LOG.info("领取前邮箱已有 %d 封未领取邮件。", remaining)
        ui.accept(frame, "mail_claim", (1135, 669))
        ui.wait("reward", timeout=15, dismiss=False)
        ui.click("reward", ui.overlays["reward"])
    raise Stop("邮件仍显示可领取，请检查邮箱。")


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


SCHEDULE_ROOMS = ((292, 214), (635, 214), (973, 214),
                  (292, 367), (635, 367), (973, 367), (292, 519),
                  (635, 519), (973, 519))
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
    ui.start((211, 652))
    _, frame = ui.wait("schedule")
    remaining, _ = ui.ratio(frame, (151, 89, 194, 116))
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
            ui.accept(frame, "schedule_run", (639, 549))
            ui.confirm("schedule_result", (641, 556), timeout=20, pause=0.65)
            _, frame = ui.wait("schedule_all")
            tickets, _ = ui.ratio(frame, SCHEDULE_LIST_TICKETS)
            if tickets != remaining - 1:
                raise Stop(f"日程券变化异常 {remaining} → {tickets}")
            remaining = tickets
        ui.travel("schedule_all", (1138, 100), "schedule_map", back=True)
        ui.travel("schedule_map", (55, 35), "schedule", back=True)
    if remaining:
        raise Stop(f"可操作日程用尽，剩余 {remaining} 张日程券。")
    LOG.info("日程券清零。")
    ui.lobby("schedule")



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


def bounty(ui, args):
    ui.start((1190, 643), (735, 398), "bounty")
    _, frame = ui.wait("bounty")
    tickets, _ = ui.ratio(frame, (152, 88, 197, 116))
    if tickets == 0:
        ui.lobby("bounty")
        return
    ui.press(frame, "bounty", (907, 195 + 122 * (args.bounty_area - 1)))
    _, frame = ui.wait("bounty_list")
    ui.client.scroll(frame, (973, 466), -16)
    _, frame = ui.wait("bounty_list")
    stage, point = highest_starred(ui, frame, "悬赏通缉")
    LOG.info("悬赏通缉选择第 %d 关。", stage)
    ui.press(frame, "bounty_list", point)
    _, frame = ui.wait("bounty_detail")
    if tickets > 1:
        ui.press(frame, "bounty_detail", (1083, 302))
    wait_sweep_amount(ui, "bounty_detail", tickets)
    LOG.info("已核对悬赏扫荡次数 %d。", tickets)
    confirm_sweep(ui, "bounty_detail", tickets, "悬赏通缉挑战券", tickets)
    frame = ui.travel("bounty_detail", (1128, 141), "bounty_list", back=True)
    remaining, _ = ui.ratio(frame, (279, 182, 324, 209))
    if remaining != 0:
        raise Stop(f"悬赏券剩余 {remaining} 张。")
    LOG.info("悬赏通缉共扫荡 %d 次。", tickets)
    ui.lobby("bounty_list")


def arena_ready(ui):
    deadline = ui.client.active_time() + 55
    while ui.client.active_time() < deadline:
        _, frame = ui.wait("arena", timeout=15)
        if ui.has(frame, "arena_ready"):
            return frame
        cooldown = ui.read(frame, (144, 514, 206, 540))
        if cooldown in {"--:--", "00:00"}:
            return frame
        time.sleep(0.9)
    raise Stop("竞技场等待时间超出 55 秒。")


def arena(ui, args):
    ui.start((1190, 643), (880, 608), "arena")
    for prize in ("arena_time", "arena_daily"):
        _, frame = ui.wait("arena", timeout=20)
        if ui.has(frame, prize):
            ui.press(frame, prize)
            ui.wait("reward", timeout=18, dismiss=False)
            ui.wait("arena", timeout=20)
    _, frame = ui.wait("arena")
    tickets, _ = ui.ratio(frame, (151, 476, 194, 501))
    changes = 0
    while tickets:
        arena_ready(ui)
        ui.travel("arena", (739, 230 + 159 * (args.arena_row - 1)), "arena_opponent")
        ui.confirm("arena_opponent", (641, 572))
        _, frame = ui.wait("arena_party", timeout=20)
        if not ui.has(frame, "arena_skip"):
            if not ui.has(frame, "arena_skip_label"):
                raise Stop("无法识别竞技场跳过对抗赛选项。")
            ui.press(frame, "arena_skip_label", (1126, 604))
            ui.wait("arena_skip")
        ui.confirm("arena_sortie", (1168, 670))
        state, frame = ui.wait(*ARENA_RESULT_BUTTONS, "arena_changed", timeout=40)
        if state == "arena_changed":
            changes += 1
            if changes > 6:
                raise Stop("竞技场对手排名连续变化。")
            ui.accept(frame, state, (640, 505))
            continue
        ui.accept(frame, state, ARENA_RESULT_BUTTONS[state])
        _, frame = ui.wait("arena", timeout=18)
        remaining, _ = ui.ratio(frame, (151, 476, 194, 501))
        if remaining != tickets - 1:
            raise Stop(f"竞技场票券变化异常 {tickets} → {remaining}")
        LOG.info("竞技场票券 %d → %d。", tickets, remaining)
        tickets = remaining
        changes = 0
    ui.lobby("arena")



AP_HEADER = (508, 8, 603, 38)
AP_HOME = (532, 22, 612, 49)
DETAIL_STAGE_NUMBER = (141, 196, 188, 235)
EVENT_STAGE_COUNT = 3
EVENT_WEIGHTED_STAGES = {12: 2, 11: 1, 10: 1}
EVENT_SWEEPS_PER_STAGE = 4
AP_STRATEGIES = {
    "1": "活动倒数三关各扫荡 4 次，剩余体力打据点防御",
    "2": "体力优先供活动倒数三关，按关卡号从小到大约 1:1:2，余量打据点防御",
}


def wait_ap(ui, state, box=AP_HEADER, timeout=22):
    deadline = ui.client.active_time() + timeout
    last_error = ""
    while ui.client.active_time() < deadline:
        _, frame = ui.wait(state, timeout=5, settle=0)
        try:
            amount, limit = ui.ratio(frame, box)
        except Stop as error:
            last_error = error
            time.sleep(0.5)
        else:
            return frame, amount, limit
    raise Stop(f"行动点读数在界面稳定后仍无法识别。{last_error}")


def choose_stage(ui, state, requested=0):
    _, frame = ui.wait(state)
    ui.client.scroll(frame, (984, 469), -18)
    for _ in range(8):
        _, frame = ui.wait(state)
        rows = ([(stage, (1124, y)) for y, stage in read_event_rows(ui, frame)]
                if state == "event_quests" else starred_rows(ui, frame))
        choices = [row for row in rows if not requested or row[0] == requested]
        if choices:
            return max(choices), frame
        ui.client.scroll(frame, (984, 469), 3)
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


def event_tail(ui):
    _, frame = ui.wait("event_quests")
    previous = ()
    for _ in range(4):
        ui.client.scroll(frame, (984, 469), -18)
        _, frame = ui.wait("event_quests")
        rows = read_event_rows(ui, frame)[-EVENT_STAGE_COUNT:]
        tail = tuple(stage for _, stage in rows)
        if tail == previous and len(tail) == EVENT_STAGE_COUNT and all(
            after == before + 1 for before, after in zip(tail, tail[1:])
        ):
            return tuple(reversed(tail)), {stage: (1124, y) for y, stage in rows}
        previous = tail
    raise Stop(f"未能核对活动倒数 {EVENT_STAGE_COUNT} 关，最后识别到 {previous}。")


def event_detail_stars(frame):
    # Each mission objective has a gold star when completed, even below the AP cost.
    strip = cv2.cvtColor(crop(frame.pixels, (153, 352, 178, 447)), cv2.COLOR_BGR2HSV)
    gold = cv2.inRange(strip, (14, 90, 145), (38, 255, 255))
    return sum(cv2.countNonZero(gold[y:y + 29]) >= 55 for y in (0, 33, 66))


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


def projected_cost(ui, frame, available):
    for box in ((991, 349, 1095, 378), (1009, 474, 1110, 502)):
        forecast = ui.read(frame, box, confidence=0.7)
        amounts = re.findall(r"\d+", forecast)
        if len(amounts) == 2:
            before, after = map(int, amounts)
            if before == available and 0 < before - after <= 100:
                return before - after
    raise Stop("无法从关卡详情核对单次行动点消耗。")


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


def weighted_sweep_share(available, weights):
    """按最大余数分配整数次数，同余数时优先靠后的活动关卡。"""
    weight_sum = sum(weights)
    shares = [divmod(available * weight, weight_sum) for weight in weights]
    spare = available - sum(count for count, _ in shares)
    order = sorted(range(len(shares)), key=lambda index: (-shares[index][1], index))
    return shares[0][0] + int(0 in order[:spare])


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


def claim_rewards(ui, page, button, point):
    claimed = 0
    for _ in range(8):
        _, frame = ui.wait(page, timeout=18)
        if not ui.has(frame, button):
            return claimed
        ui.accept(frame, button, point)
        ui.wait("reward", timeout=16, dismiss=False)
        ui.wait(page, timeout=20)
        claimed += 1
    raise Stop(f"{page} 的领取按钮连续出现。")


def open_event_stage(ui, stage, current, point):
    if current == stage:
        return
    if current == stage + 1:
        _, frame = ui.wait("event_detail")
        ui.key(frame, "event_detail", "Left")
        try:
            wait_stage(ui, "event_detail", stage)
        except ScreenTimeout:
            _, frame = ui.wait("event_detail")
            if ui.number(frame, DETAIL_STAGE_NUMBER) != current:
                raise
        else:
            return
    if current is None:
        _, frame = ui.wait("event_quests")
    else:
        ui.travel("event_detail", (1128, 140), "event_quests", back=True)
        selected, frame = choose_stage(ui, "event_quests", stage)
        if selected is None:
            raise Stop(f"无法重新定位活动第 {stage:02d} 关。")
        _, point = selected
    ui.press(frame, "event_quests", point)
    wait_stage(ui, "event_detail", stage)


def event(ui, args):
    if args.event_cap == 0:
        LOG.info("活动扫荡次数上限为 0，本次不分配行动点。")
        return
    home = ui.home()
    event_hint = ui.has(home, "home_event_hint")
    ui.travel("home", (1190, 643), "campaign")
    try:
        ui.wait("event_badge", timeout=9)
    except ScreenTimeout:
        if event_hint:
            raise Stop("大厅显示活动进行中，业务区的活动入口未能识别。")
        LOG.info("业务区未找到进行中的限时活动。")
        ui.lobby("campaign")
        return
    ui.travel("event_badge", (105, 168), "event")
    ui.travel("event", (942, 109), "event_quests")
    weighted = args.ap_strategy == "2"
    if args.event_stage:
        selected, _ = choose_stage(ui, "event_quests", args.event_stage)
        if selected is None:
            raise Stop(f"未定位到活动第 {args.event_stage:02d} 关。")
        stage, point = selected
        targets = (stage,)
        points = {stage: point}
    else:
        targets, points = event_tail(ui)
        if weighted and targets != tuple(EVENT_WEIGHTED_STAGES):
            raise Stop(f"策略 2 需要确认活动第 10、11、12 关，当前识别到 {tuple(reversed(targets))}。")

    eligible = {}
    current = None
    for stage in targets:
        try:
            open_event_stage(ui, stage, current, points[stage])
        except ScreenTimeout:
            if weighted or args.event_stage:
                raise
            state, frame = ui.wait("event_detail", "event_quests", timeout=5)
            current = ui.number(frame, DETAIL_STAGE_NUMBER) if state == "event_detail" else None
            if current != stage:
                LOG.warning("活动第 %02d 关无法进入详情，跳过该关。", stage)
                continue
        current = stage
        _, frame = ui.wait("event_detail")
        stars = event_detail_stars(frame)
        LOG.info("活动第 %02d 关详情确认 %d/3 星。", stage, stars)
        if stars == 3:
            eligible[stage] = EVENT_WEIGHTED_STAGES[stage] if weighted and not args.event_stage else 1
        elif weighted or args.event_stage:
            raise Stop(f"活动第 {stage:02d} 关未确认三星，尚未提交活动扫荡。")
        else:
            LOG.warning("活动第 %02d 关未确认达到三星，跳过该关。", stage)
    if weighted:
        LOG.info("活动扫荡权重 %s。", "，".join(
            f"第 {stage:02d} 关 ×{weight}" for stage, weight in reversed(eligible.items())
        ) or "无可扫荡关卡")
    else:
        LOG.info("活动扫荡计划 %s，各最多 %d 次。",
                 " → ".join(f"{stage:02d}" for stage in eligible) or "无可扫荡关卡",
                 EVENT_SWEEPS_PER_STAGE)

    total = 0
    costs = {}
    weights = tuple(eligible.values())
    for index, stage in enumerate(eligible):
        cap = None if args.event_cap is None else args.event_cap - total
        if cap == 0:
            break
        if not weighted:
            cap = EVENT_SWEEPS_PER_STAGE if cap is None else min(cap, EVENT_SWEEPS_PER_STAGE)
        open_event_stage(ui, stage, current, points[stage])
        current = stage
        swept, cost = sweep_ap_stage(ui, args, "event_detail", "活动", stage, cap=cap,
                                     weights=weights[index:] if weighted else ())
        total += swept
        if weighted and cost is not None:
            costs[stage] = cost

    if costs:
        _, ap, _ = wait_ap(ui, "event_detail")
        # 不同关卡单价可能不同，将仍买得起活动扫荡的体力用完。
        for stage, cost in costs.items():
            cap = None if args.event_cap is None else args.event_cap - total
            if cap == 0:
                break
            if ap - args.reserve_ap < cost:
                continue
            LOG.info("剩余行动点可用于活动第 %02d 关，继续扫荡。", stage)
            open_event_stage(ui, stage, current, points[stage])
            current = stage
            swept, _ = sweep_ap_stage(ui, args, "event_detail", "活动", stage, cap=cap)
            total += swept
            _, ap, _ = wait_ap(ui, "event_detail")

    if current is not None:
        ui.travel("event_detail", (1128, 140), "event_quests", back=True)
    LOG.info("活动合计扫荡 %d 次。", total)
    ui.lobby("event_quests")


def defense(ui, args):
    frame = ui.home()
    ap, _ = ui.ratio(frame, AP_HOME)
    if ap <= args.reserve_ap:
        LOG.info("剩余行动点 %d，已到预留值 %d。", ap, args.reserve_ap)
        return
    ui.start((1190, 643), (722, 509), "commission")
    ui.travel("commission", (929, 205), "defense_list")
    selected, frame = choose_stage(ui, "defense_list")
    if selected is None:
        raise Stop("未找到三星可扫荡的据点防御关卡。")
    stage, point = selected
    LOG.info("据点防御选择最高三星第 %02d 关。", stage)
    ui.press(frame, "defense_list", point)
    wait_stage(ui, "defense_detail", stage)
    sweep_ap_stage(ui, args, "defense_detail", "据点防御", stage)
    ui.travel("defense_detail", (1128, 140), "defense_list", back=True)
    ui.lobby("defense_list")


def daily(ui, args):
    ui.start((53, 231))
    state, _ = ui.wait("daily", "companion_prompt", timeout=16)
    if state == "companion_prompt":
        ui.home()
        ui.start((53, 231))
    ui.click("daily", (576, 110))
    claimed = claim_rewards(ui, "daily", "daily_claim", (1150, 668))
    _, frame = ui.wait("daily")
    button_area = crop(frame.pixels, (925, 643, 1024, 693))
    yellow = cv2.inRange(cv2.cvtColor(button_area, cv2.COLOR_BGR2HSV),
                         (15, 100, 170), (38, 255, 255))
    if np.mean(yellow > 0) > 0.38 and ui.read(frame, (945, 651, 1007, 683)) == "领取":
        ui.accept(frame, "daily", (976, 667))
        deadline = ui.client.active_time() + 16
        while ui.client.active_time() < deadline:
            _, frame = ui.wait("daily", timeout=12)
            if ui.read(frame, (945, 651, 1007, 683)) == "完成":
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
    _, ap, _ = wait_ap(ui, "home", AP_HOME)
    LOG.info("工作任务奖励领取后剩余 %d 行动点。", ap)


STEPS = (
    ("signin", "签到", signin),
    ("mail", "邮件", mail),
    ("cafe", "咖啡厅", cafe),
    ("schedule", "日程", schedule),
    ("bounty", "悬赏通缉", bounty),
    ("arena", "战术对抗赛", arena),
    ("event", "活动扫荡", event),
    ("defense", "据点防御", defense),
    ("daily", "工作任务全部领取", daily),
)


def bounded_int(minimum, maximum):
    def parse(value):
        number = int(value)
        if not minimum <= number <= maximum:
            raise argparse.ArgumentTypeError(f"应在 {minimum} 至 {maximum} 之间")
        return number
    return parse


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="蔚蓝档案 Windows 客户端日常。启动时选择活动和据点防御的体力分配策略。",
    )
    parser.add_argument("--only", nargs="+", choices=[key for key, _, _ in STEPS],
                        help="只执行所列模块，仍按日常顺序运行")
    parser.add_argument("--ap-strategy", choices=tuple(AP_STRATEGIES),
                        help="预选体力策略，1 为各 4 次，2 为活动优先按比例分配")
    parser.add_argument("--event-stage", type=bounded_int(0, 99), default=0,
                        help="单独扫荡指定活动关卡，0 表示选择活动倒数三关")
    parser.add_argument("--event-cap", type=bounded_int(0, 99),
                        help="限制活动总扫荡次数，默认按所选体力策略执行")
    parser.add_argument("--reserve-ap", type=bounded_int(0, 999), default=0,
                        help="预留行动点，默认 0")
    parser.add_argument("--bounty-area", type=bounded_int(1, 5), default=1,
                        help="悬赏共享票券投向第几个区域，默认 1 公路")
    parser.add_argument("--arena-row", type=bounded_int(1, 3), default=3,
                        help="默认挑战竞技场列表第 3 个对手")
    parser.add_argument("--window", help="游戏窗口的标题或唯一标题片段")
    parser.add_argument("--dry-run", action="store_true", help="只验证大厅和显示执行顺序，不发送输入")
    parser.add_argument("--log-dir", type=Path, default=ROOT / "logs", help="保存执行记录和失败截图的目录")
    return parser.parse_args(argv)


def select_ap_strategy(args, steps):
    if args.ap_strategy is not None:
        return args.ap_strategy
    if args.dry_run or args.event_cap == 0 or all(key != "event" for key, _, _ in steps):
        return "1"
    for key, text in AP_STRATEGIES.items():
        print(f"{key}. {text}")
    while True:
        try:
            selected = input("请选择体力分配策略（1 / 2）：").strip()
        except EOFError as error:
            raise Stop("未读取到策略编号。可通过 --ap-strategy 1 或 2 指定。") from error
        if selected in AP_STRATEGIES:
            return selected
        print("请输入 1 或 2。")


def main(argv=None):
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = parse_args(argv)
    args.log_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}"
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler(sys.stdout),
                  logging.FileHandler(args.log_dir / f"{stamp}.log", encoding="utf-8")],
    )
    steps = [step for step in STEPS if args.only is None or step[0] in args.only]
    LOG.info("操作拓扑 %s", " → ".join(label for _, label, _ in steps))
    mutex = KERNEL32.CreateMutexW(None, False, "Local\\BlueArchiveDailyScript")
    if not mutex:
        LOG.error("无法创建运行锁。")
        return 2
    already_running = KERNEL32.GetLastError() == 183
    client = None
    try:
        if already_running:
            raise Stop("已有一份日常脚本正在运行。")
        args.ap_strategy = select_ap_strategy(args, steps)
        if any(key == "event" for key, _, _ in steps):
            LOG.info("体力策略 %s。%s。预留 %d，活动总次数上限 %s。",
                     args.ap_strategy, AP_STRATEGIES[args.ap_strategy], args.reserve_ap,
                     args.event_cap if args.event_cap is not None else "不限")
        client = Client(args.window, focus_timeout=0 if args.dry_run else FOCUS_RECOVERY_SECONDS)
        client.focus(allow_switch=not args.dry_run)
        ui = UI(client)
        if args.dry_run:
            frame = ui.wait("home", timeout=5, dismiss=False)[1]
            ap, limit = ui.ratio(frame, AP_HOME)
            LOG.info("大厅识别成功，体力 %d/%d。", ap, limit)
            return 0
        ui.home()
        for key, label, action in steps:
            LOG.info("开始 %s (%s)", label, key)
            action(ui, args)
            LOG.info("完成 %s (%s)", label, key)
        LOG.info("运行结束。")
        return 0
    except (Stop, KeyboardInterrupt, OSError, win32gui.error) as exc:
        LOG.error("已停止 %s", exc)
        if client is not None and client.last is not None:
            path = args.log_dir / f"{stamp}-stop.png"
            Image.fromarray(cv2.cvtColor(client.last.pixels, cv2.COLOR_BGR2RGB)).save(path)
            LOG.info("最后识别画面 %s", path)
        return 1
    finally:
        KERNEL32.CloseHandle(mutex)


if __name__ == "__main__":
    raise SystemExit(main())


import ctypes
import time

import win32con
import win32gui
import win32process

from .common import HEIGHT, LOG, WIDTH
from .window import USER32, Window, WindowError

VIRTUAL_KEYS = {
    "Enter": win32con.VK_RETURN, "F": ord("F"), "Esc": win32con.VK_ESCAPE,
    "Left": win32con.VK_LEFT,
}


class Controller(Window):
    def key(self, frame, key):
        if self.bounds() != frame.bounds:
            raise WindowError("检测后游戏窗口位置或大小发生变化。")
        virtual_key = VIRTUAL_KEYS[key]
        USER32.keybd_event(virtual_key, 0, 0, 0)
        try:
            time.sleep(0.065)
        finally:
            USER32.keybd_event(virtual_key, 0, win32con.KEYEVENTF_KEYUP, 0)

    def move_cursor(self, frame, point):
        x, y = point
        if not (0 <= x < WIDTH and 0 <= y < HEIGHT):
            raise WindowError(f"坐标越界 {point}")
        left, top, right, bottom = frame.bounds
        physical = (left + round(x * (right - left) / WIDTH),
                    top + round(y * (bottom - top) / HEIGHT))
        for delay in (0, 0.15, 0.35):
            time.sleep(delay)
            if self.bounds() != frame.bounds:
                raise WindowError("检测后游戏窗口位置或大小发生变化。")
            window = win32gui.WindowFromPoint(physical)
            if not window or win32process.GetWindowThreadProcessId(window)[1] != self.pid:
                raise WindowError("操作位置被其他窗口遮挡。")
            ctypes.set_last_error(0)
            if USER32.SetCursorPos(*physical):
                return
            error = ctypes.get_last_error()
            LOG.warning("Windows 暂未移动鼠标到 (%d, %d)，错误码 %d。", *physical, error)
        raise WindowError(f"无法移动到游戏位置 {point}，Windows 错误码 {error}。")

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

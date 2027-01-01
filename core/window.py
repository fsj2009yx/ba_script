import ctypes
import time

import win32con
import win32gui
import win32process

from .common import LOG, FocusLost, Stop
from .config import DEFAULT_WINDOW_NAMES

FOCUS_RECOVERY_SECONDS = 60
USER32 = ctypes.WinDLL("user32", use_last_error=True)
KERNEL32 = ctypes.windll.kernel32
KERNEL32.CreateMutexW.restype = ctypes.c_void_p
KERNEL32.CloseHandle.argtypes = [ctypes.c_void_p]


class WindowError(Stop):
    """输入环境发生变化，不能继续发送操作。"""


class Window:
    def __init__(self, title=None, *, window_names=DEFAULT_WINDOW_NAMES, focus_timeout=FOCUS_RECOVERY_SECONDS):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except OSError:
            USER32.SetProcessDPIAware()

        fragment = title.casefold() if title else None
        names = {fragment} if fragment else {name.casefold() for name in window_names}
        exact = []
        partial = []

        def find(handle, _):
            if not win32gui.IsWindowVisible(handle):
                return
            caption = win32gui.GetWindowText(handle).casefold()
            if caption in names:
                exact.append(handle)
            elif fragment and fragment in caption:
                partial.append(handle)

        win32gui.EnumWindows(find, None)
        windows = exact or partial
        if len(windows) != 1:
            raise WindowError(
                f"找到 {len(windows)} 个游戏窗口。请检查 config.toml 的 window_names 或用 --window 指定唯一标题。"
            )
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
                raise WindowError("游戏窗口已关闭。")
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
            raise WindowError("请把游戏窗口放在前台后运行检查。")
        LOG.info("请在 12 秒内切换到游戏窗口。")
        if not self.wait_for_foreground(12):
            raise WindowError("游戏窗口未取得前台焦点。")

    def recover_focus(self):
        if not self.focus_timeout:
            raise FocusLost("游戏窗口失去前台焦点。")
        started = time.monotonic()
        LOG.warning("游戏失去焦点，已暂停输入。请在 %d 秒内切回游戏。", self.focus_timeout)
        if not self.wait_for_foreground(self.focus_timeout):
            raise WindowError("等待游戏重新获得焦点超时。")
        self.paused_seconds += time.monotonic() - started
        LOG.info("游戏已回到前台，重新识别当前界面。")

    def bounds(self):
        if win32gui.GetForegroundWindow() != self.handle:
            raise FocusLost("游戏窗口失去前台焦点。")
        _, _, width, height = win32gui.GetClientRect(self.handle)
        if width < 960 or abs(width / max(1, height) - 16 / 9) > 0.04:
            raise WindowError(f"需要至少 960 像素宽的 16:9 游戏画面，当前为 {width}×{height}。")
        left, top = win32gui.ClientToScreen(self.handle, (0, 0))
        return left, top, left + width, top + height

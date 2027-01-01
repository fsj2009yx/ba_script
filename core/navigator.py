import time

from services.popup import OVERLAYS

from .common import HEIGHT, LOG, WIDTH, ScreenTimeout, Stop
from .fallback import Routes
from .recovery import BACK_STATES, HOME_STATES, recover_home
from .vision import Vision

KEY_HINTS = {"Enter": "enter_hint", "F": "f_hint"}
CAMPAIGN_PARENTS = {
    "bounty_list": "bounty",
    "bounty": "campaign",
    "arena": "campaign",
    "event_quests": "campaign",
    "defense_list": "commission",
    "commission": "campaign",
}


class UI(Vision):
    overlays = OVERLAYS

    def __init__(self, client, recovery):
        super().__init__(recovery)
        self.client = client
        self.routes = Routes(self.anchors)
        self.fallbacks = 0
        self.recorder = None

    def remaining(self, frame, state, box):
        try:
            return self.ratio(frame, box)[0]
        except Stop:
            if self.has(frame, state) and self.has(frame, state + "_empty"):
                self.note_fallback(f"{state} 零余额模板")
                return 0
            raise

    def note_fallback(self, name):
        self.fallbacks += 1
        LOG.warning("启用坐标或模板兜底 %s", name)

    def route(self, name, *, fallback=False):
        return self.routes.run(self, name, fallback=fallback)

    def record(self, frame, anchor, action=None):
        if self.recorder:
            self.recorder.observe(frame, anchor, action)

    def scroll(self, frame, anchor, point, ticks):
        if not self.has(frame, anchor):
            raise Stop(f"滚动前无法确认页面 {anchor}")
        self.record(frame, anchor, ["scroll", *point, ticks])
        self.client.scroll(frame, point, ticks)

    def wait(self, *states, timeout=None, dismiss=True, settle=0.38):
        if timeout is None:
            timeout = self.recovery.page_timeout
        deadline = self.client.active_time() + timeout
        last_overlay = None
        previous_pixels = None
        repeats = 0
        last_state = None
        since = 0
        while self.client.active_time() < deadline:
            frame = self.client.frame()
            state = next((name for name in states if self.has(frame, name)), None)
            now = self.client.active_time()
            if state != last_state:
                last_state, since = state, now
            if state and now - since >= settle:
                self.record(frame, state)
                return state, frame
            if state is None and dismiss:
                for overlay, point in self.overlays.items():
                    if self.has(frame, overlay):
                        # 多个连续的好感升级弹窗可能使用同一模板，只限制实际没有变化的画面。
                        sample = frame.pixels[100:610:8, 160:1120:8].astype("int16")
                        unchanged = last_overlay == overlay and abs(sample - previous_pixels).mean() < 2
                        repeats = repeats + 1 if unchanged else 1
                        previous_pixels = sample
                        last_overlay = overlay
                        if repeats > self.recovery.max_same_screen_actions:
                            raise ScreenTimeout(f"弹窗未关闭 {overlay}")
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
        self.record(frame, anchor, ["click", *point])
        self.client.click(frame, point)
        time.sleep(pause)

    def accept(self, frame, anchor, point, pause=0.38, *, key="Enter"):
        if not self.has(frame, anchor):
            raise Stop(f"确认前无法识别按钮 {anchor}")
        x, y = point
        hint = KEY_HINTS[key]
        if self.locate(
            frame, hint, (max(0, x - 42), max(0, y - 4), min(WIDTH, x + 42), min(HEIGHT, y + 56))
        ):
            self.key(frame, anchor, key, pause=pause)
        else:
            self.press(frame, anchor, point, pause=pause)

    def key(self, frame, anchor, key, pause=0.38):
        if not self.has(frame, anchor):
            raise Stop(f"发送 {key} 前无法确认界面 {anchor}")
        LOG.info("%s → %s", anchor, key)
        self.record(frame, anchor, ["key", key])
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
        for attempt in range(1 + self.recovery.coordinate_retries + int(back)):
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
                    return self.wait(*destinations, timeout=self.recovery.loading_timeout)[1]
        raise Stop(f"导航未生效 {origin} → {' / '.join(destinations)}。")

    def startup(self):
        frame = self.client.frame()
        if (
            not self.has(frame, "home")
            and self.has(frame, "idle_monitor")
            and self.has(frame, "idle_window")
        ):
            self.note_fallback("大厅隐藏菜单，点击背景一次唤醒")
            self.press(frame, "idle_monitor", (390, 115))
            return self.home()
        if not any(self.has(frame, name) for name in HOME_STATES) and any(
            self.has(frame, name) for name in BACK_STATES
        ):
            recover_home(self)
        return self.home()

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

    def open_campaign(self):
        """穿插任务可从业务区继续，异常恢复后则从大厅重新打开。"""
        state, frame = self.wait("home", "campaign", settle=0)
        return frame if state == "campaign" else self.route("common.campaign")

    def back_to_campaign(self, state):
        while state in CAMPAIGN_PARENTS:
            parent = CAMPAIGN_PARENTS[state]
            self.travel(state, (56, 36), parent, back=True)
            state = parent
        if state != "campaign":
            raise Stop(f"未知的业务区返回路径 {state}")

    def lobby(self, state):
        if state in CAMPAIGN_PARENTS:
            self.back_to_campaign(state)
            state = "campaign"
        self.travel(state, (56, 36), *HOME_STATES, back=True)
        return self.home()

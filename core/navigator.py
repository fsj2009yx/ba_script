import time

from services.popup import OVERLAYS

from .common import HEIGHT, LOG, ScreenTimeout, Stop, WIDTH
from .vision import Vision

KEY_HINTS = {"Enter": "enter_hint", "F": "f_hint"}
HOME_STATES = ("home", "companion_prompt", "companion")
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

    def __init__(self, client):
        super().__init__()
        self.client = client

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

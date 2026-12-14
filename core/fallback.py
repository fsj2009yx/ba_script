"""仅使用审核过的导航数据，每一步都验证来源和目标。"""

import json
from pathlib import Path

from .common import HEIGHT, ROOT, WIDTH, Stop


class Routes:
    def __init__(self, anchors, directory: Path = ROOT / "routes"):
        self.paths = {}
        for path in sorted(directory.glob("*.json")):
            try:
                self._load(path, anchors)
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                raise Stop(f"坐标配置格式错误 {path}，{exc}") from exc
        if not self.paths:
            raise Stop(f"缺少坐标配置 {directory}")

    def _load(self, path, anchors):
        data = json.loads(path.read_text(encoding="utf8"))
        if data["resolution"] != [WIDTH, HEIGHT]:
            raise Stop(f"坐标分辨率不匹配 {path}")
        for label, steps in data["routes"].items():
            name = f"{path.stem}.{label}"
            if not steps:
                raise Stop(f"空路径 {name}")
            last = None
            for step in steps:
                origin = step["from"]
                x, y = step["click"]
                dest = step["to"].split("|")
                if (
                    not all(a in anchors for a in [origin, *dest])
                    or (last and origin not in last)
                    or type(x) is not int
                    or type(y) is not int
                    or not (0 <= x < WIDTH and 0 <= y < HEIGHT)
                    or step.get("key") not in (None, "Enter", "F")
                    or origin in {"sweep_confirm", "arena_sortie", "schedule_run"}
                ):
                    raise Stop(f"非法导航步骤 {name} {step}")
                last = dest
            self.paths[name] = steps

    def steps(self, name):
        if name not in self.paths:
            raise Stop(f"未配置导航路径 {name}")
        return self.paths[name]

    def point(self, name):
        return tuple(self.steps(name)[0]["click"])

    def run(self, ui, name, *, fallback=False):
        if fallback:
            ui.note_fallback(name)
        for step in self.steps(name):
            origin = step["from"]
            point = tuple(step["click"])
            targets = step["to"].split("|")
            if "key" in step:
                # 领取按钮仅提交一次，防止在延迟时重复确认。
                ui.confirm(origin, point, key=step["key"])
                frame = ui.wait(*targets, timeout=18, dismiss=False)[1]
            else:
                frame = ui.travel(origin, point, *targets)
        return frame

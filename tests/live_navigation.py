"""显式调用的实机冒烟测试。禁用活动入口和关卡 OCR，禁止提交扫荡。"""

from unittest.mock import patch

from ba_daily import main
from core.common import ROOT, ScreenTimeout
from core.navigator import UI
from core.vision import EVENT_COUNTDOWN_BOX
from services.stages import DETAIL_STAGE_NUMBER
from tests.settings import CONFIG


def run():
    original = UI.read
    numeric = UI.numeric_text
    original_route = UI.route
    inject = True
    observations = []

    def timeout_once(self, name, **kwargs):
        nonlocal inject
        frame = original_route(self, name, **kwargs)
        if name == "event.open":
            observations.append(name)
            if inject:
                inject = False
                raise ScreenTimeout("实机测试主动注入活动页面超时")
        return frame

    def fail_number(self, frame, box, *args, **kwargs):
        if box == DETAIL_STAGE_NUMBER:
            self.ocr_failures += 1
            return ""
        return numeric(self, frame, box, *args, **kwargs)

    def fail_navigation(self, frame, box, *args, **kwargs):
        if box in (EVENT_COUNTDOWN_BOX, DETAIL_STAGE_NUMBER) or box[0] == 707:
            self.ocr_failures += 1
            return ""
        return original(self, frame, box, *args, **kwargs)

    with (
        # 使用固定的测试关卡、重试次数和策略，避免个人配置跳过待测路径。
        patch("ba_daily.load", return_value=CONFIG),
        patch.object(UI, "route", timeout_once),
        patch.object(UI, "read", fail_navigation),
        patch.object(UI, "numeric_text", fail_number),
        patch("services.sweep.submit_sweep", side_effect=AssertionError("测试禁止扫荡")),
    ):
        code = main(
            [
                "--only",
                "event",
                "--reserve-ap",
                "999",
                "--ap-strategy",
                "2",
                "--record",
                "--log-dir",
                str(ROOT / "logs" / "navigation-test"),
            ]
        )
        if len(observations) != 2:
            raise AssertionError(f"需实际进入两次活动页面，当前 {len(observations)} 次")
        return code


if __name__ == "__main__":
    raise SystemExit(run())

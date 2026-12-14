"""显式调用的实机冒烟测试。禁用活动入口和关卡 OCR，禁止提交扫荡。"""
from unittest.mock import patch

from ba_daily import main
from core.navigator import UI
from core.vision import EVENT_COUNTDOWN_BOX
from services.stages import DETAIL_STAGE_NUMBER


def run():
    original = UI.read
    numeric = UI.numeric_text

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

    with (patch.object(UI, "read", fail_navigation),
          patch.object(UI, "numeric_text", fail_number),
          patch("services.sweep.submit_sweep", side_effect=AssertionError("测试禁止扫荡"))):
        return main(["--only", "event", "--reserve-ap", "999", "--ap-strategy", "2", "--record"])


if __name__ == "__main__":
    raise SystemExit(run())

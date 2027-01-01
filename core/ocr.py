import re

import cv2
from rapidocr_onnxruntime import RapidOCR

from .common import LOG, Stop
from .config import Recovery


def crop(image, box):
    x1, y1, x2, y2 = box
    return image[y1:y2, x1:x2]


class Reader:
    def __init__(self, recovery: Recovery):
        self.recovery = recovery
        self.ocr_failures = 0
        self._engine = RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)

    def ocr(self, area, **kwargs):
        # 捕获范围仅覆盖第三方推理调用，窗口和输入异常继续上抛。
        try:
            return self._engine(area, **kwargs)
        except Exception as exc:  # noqa: BLE001 - RapidOCR 对不同后端没有统一异常类型
            if self.ocr_failures == 0:
                LOG.warning("OCR 引擎异常 %s", exc)
            self.ocr_failures += 1
            return None, None

    def read(self, frame, box, confidence=0.78):
        area = crop(frame.pixels, box)
        area = cv2.resize(area, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        previous_failures = self.ocr_failures
        results, _ = self.ocr(area, use_det=False, use_cls=False, use_rec=True)
        if not results or results[0][1] < confidence:
            self.ocr_failures = previous_failures + 1
            return ""
        return (
            re.sub(r"\s+", "", results[0][0])
            .replace("／", "/")
            .replace("：", ":")
            .replace("，", ",")
            .replace("－", "-")
        )

    def numeric_text(self, frame, box, pattern, confidence=0.78):
        raw = self.read(frame, box, confidence)
        if re.fullmatch(pattern, raw):
            return raw
        for scale in (2, 4, 5, 6, 7)[: self.recovery.ocr_retries]:
            area = cv2.resize(crop(frame.pixels, box), None, fx=scale, fy=scale)
            results, _ = self.ocr(area, use_det=False, use_cls=False, use_rec=True)
            if results and results[0][1] >= confidence:
                raw = re.sub(r"\s+", "", results[0][0]).replace("／", "/")
                if re.fullmatch(pattern, raw):
                    break
        return raw

    def ratio(self, frame, box):
        pattern = r"(\d{1,4})/(\d{1,4})"
        raw = self.numeric_text(frame, box, pattern)
        numbers = re.fullmatch(pattern, raw)
        if not numbers:
            raise Stop(f"无法识别资源计数 {raw!r}，区域 {box}")
        current, limit = map(int, numbers.groups())
        if not 0 < limit <= 2000 or current < 0 or current > 2000:
            raise Stop(f"资源计数超出预期 {raw!r}")
        return current, limit

    def number(self, frame, box):
        raw = self.numeric_text(frame, box, r"\d{1,4}", confidence=0.72)
        if not re.fullmatch(r"\d{1,4}", raw):
            raise Stop(f"无法识别数字 {raw!r}，区域 {box}")
        return int(raw)

import re

import cv2
from rapidocr_onnxruntime import RapidOCR

from .common import Stop


def crop(image, box):
    x1, y1, x2, y2 = box
    return image[y1:y2, x1:x2]


class Reader:
    def __init__(self):
        self.ocr = RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)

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

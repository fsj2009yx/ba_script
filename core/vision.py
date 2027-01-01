import json
from dataclasses import dataclass

import cv2
import numpy as np

from .common import HEIGHT, ROOT, WIDTH
from .ocr import Reader, crop

EVENT_COUNTDOWN_BOX = (22, 92, 183, 125)


@dataclass(frozen=True)
class Anchor:
    image: np.ndarray
    x: int
    y: int

    @property
    def center(self):
        height, width = self.image.shape[:2]
        return self.x + width // 2, self.y + height // 2


class Vision(Reader):
    def __init__(self, recovery):
        super().__init__(recovery)
        self.anchors = {}
        for file in ("ba_ui.npz", "supplement.npz"):
            with np.load(ROOT / "assets" / file, allow_pickle=False) as bundle:
                for name, x, y in json.loads(str(bundle["metadata"])):
                    self.anchors[name] = Anchor(bundle[name], x, y)

    def locate(self, frame, name, box):
        anchor = self.anchors[name]
        area = crop(frame.pixels, box)
        height, width = anchor.image.shape[:2]
        if area.shape[0] < height or area.shape[1] < width:
            return None
        scores = cv2.matchTemplate(area, anchor.image, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        numeric = name == "bounty_ten" or name.endswith("_empty") or name.startswith(("row_", "detail_"))
        if score < (0.987 if numeric else 0.83):
            return None
        candidate = area[y : y + height, x : x + width]
        color_tolerance = {"reward": 40, "enter_hint": 28, "f_hint": 28}.get(name, 17)
        diff = cv2.absdiff(candidate, anchor.image)
        if numeric and np.count_nonzero(diff.max(axis=2) > 40) > 5:
            return None
        if diff.mean() > color_tolerance:
            return None
        return (box[0] + x + width // 2, box[1] + y + height // 2)

    def has(self, frame, name):
        if name == "event_badge":
            return self.has(frame, "campaign") and self.read(frame, EVENT_COUNTDOWN_BOX).startswith(
                "距离结束还剩"
            )
        anchor = self.anchors[name]
        height, width = anchor.image.shape[:2]
        x, y = anchor.x, anchor.y
        return (
            self.locate(
                frame,
                name,
                (
                    max(0, x - 3),
                    max(0, y - 3),
                    min(WIDTH, x + width + 3),
                    min(HEIGHT, y + height + 3),
                ),
            )
            is not None
        )

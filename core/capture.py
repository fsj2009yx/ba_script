from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageGrab

from .common import FocusLost, HEIGHT, WIDTH
from .controller import Controller
from .window import WindowError


@dataclass(frozen=True)
class Frame:
    pixels: np.ndarray
    bounds: tuple[int, int, int, int]


class Client(Controller):
    def frame(self):
        for _ in range(3):
            try:
                bounds = self.bounds()
                screenshot = ImageGrab.grab(bbox=bounds, all_screens=True)
                if self.bounds() != bounds:
                    continue
            except FocusLost:
                self.recover_focus()
                continue
            pixels = cv2.cvtColor(
                np.asarray(screenshot.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)),
                cv2.COLOR_RGB2BGR,
            )
            self.last = Frame(pixels, bounds)
            return self.last
        raise WindowError("焦点或窗口位置持续变化，无法取得稳定截图。")

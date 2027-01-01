"""离线检查一张 1280×720 日志截图的可见锚点。"""

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.capture import Frame
from core.config import RECOVERY
from core.vision import Vision

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", type=Path, nargs="+")
    args = parser.parse_args()
    vision = Vision(RECOVERY)
    for path in args.images:
        pixels = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
        if pixels is None or pixels.shape[:2] != (720, 1280):
            parser.error(f"{path} 需要 1280x720 的截图")
        frame = Frame(pixels, (0, 0, 1280, 720))
        print(path.name, [a for a in vision.anchors if vision.has(frame, a)])

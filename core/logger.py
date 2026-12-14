import logging
import os
import sys
import time

import cv2
from PIL import Image


def init_logging(args):
    args.log_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(args.log_dir / f"{stamp}.log", encoding="utf-8"),
        ],
    )
    return stamp


def save_frame(frame, path):
    Image.fromarray(cv2.cvtColor(frame.pixels, cv2.COLOR_BGR2RGB)).save(path)

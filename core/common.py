import logging
from pathlib import Path

WIDTH, HEIGHT = 1280, 720
ROOT = Path(__file__).resolve().parents[1]
LOG = logging.getLogger("BA")


class Stop(RuntimeError):
    """界面异常或读数不确定时停止。"""


class FocusLost(Stop):
    """游戏不在前台，当前截图或输入已失效。"""


class ScreenTimeout(Stop):
    """前台画面持续未进入预期状态。"""

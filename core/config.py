"""配置在第一次使用时读取，参数错误在向游戏发送输入前报告。"""

import tomllib
from dataclasses import dataclass

from .common import ROOT, Stop


@dataclass(frozen=True)
class Recovery:
    ocr_retries: int
    coordinate_retries: int
    task_retries: int
    page_timeout: int
    loading_timeout: int
    max_same_screen_actions: int
    focus_timeout: int
    continue_on_failure: bool


def load(path=ROOT / "config.toml"):
    try:
        with path.open("rb") as f:
            config = tomllib.load(f)
        settings = Recovery(**config["recovery"])
        for name, value in vars(settings).items():
            if name == "continue_on_failure":
                if type(value) is not bool:
                    raise ValueError(name)
                continue
            minimum = 0 if name.endswith("retries") or name == "focus_timeout" else 1
            maximum = 5 if name.endswith("retries") else 300
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError(name)
        fixed = config["strategy"]["fixed"]["per_stage"]
        weighted = config["strategy"]["weighted"]
        stages, weights = weighted["stages"], weighted["weights"]
        if (
            stages != [10, 11, 12]
            or len(weights) != 3
            or any(type(n) is not int or not 1 <= n <= 99 for n in [fixed, *stages, *weights])
        ):
            raise ValueError("关卡、次数或权重")
        return settings, fixed, dict(zip(reversed(stages), reversed(weights)))
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Stop(f"配置错误 {path}，{e}") from e


RECOVERY, FIXED, WEIGHTS = load()

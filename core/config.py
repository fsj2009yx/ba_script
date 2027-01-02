"""启动时读取并校验配置。策略按 TOML 中的定义顺序保存。"""

import tomllib
from dataclasses import dataclass, fields
from itertools import pairwise
from pathlib import Path
from typing import ClassVar

from .common import LOG, ROOT, Stop

DEFAULT_WINDOW_NAMES = ("ブルーアーカイブ", "Blue Archive", "蔚蓝档案", "BlueArchive", "ブルアカ")
BOUNTY_NAMES = ("公路", "铁路", "讲堂", "街道", "宅邸")
SCHEDULE_NAMES = (
    "夏莱业务区", "夏莱生活区", "格黑娜中央区", "阿拜多斯高等学院", "千禧年学习区",
    "圣三一广场区", "红冬联邦学院", "百鬼夜行中心部", "D.U.白鸟区", "山海经中央特区",
    "春叶原", "狂猎综合艺术区",
)

OPTION_LIMITS = {
    "reserve_ap": (0, 999),
    "event_stage": (0, 99),
    "event_cap": (0, 99),
    "bounty_area": (1, len(BOUNTY_NAMES)),
    "arena_row": (1, 3),
}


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


@dataclass(frozen=True)
class Defaults:
    reserve_ap: int = 0
    event_stage: int = 0
    event_cap: int | None = None
    bounty_area: int = 1
    arena_row: int = 3
    schedule_locations: tuple[int, ...] = (2, 1, 3, 4, 5)
    window_names: tuple[str, ...] = DEFAULT_WINDOW_NAMES


@dataclass(frozen=True)
class FixedStrategy:
    name: str
    per_stage: int
    kind: ClassVar[str] = "fixed"


@dataclass(frozen=True)
class WeightedStrategy:
    name: str
    stage_weights: tuple[tuple[int, int], ...]  # 关号升序，每个关号与权重一起保存
    kind: ClassVar[str] = "weighted"


type Strategy = FixedStrategy | WeightedStrategy


@dataclass(frozen=True)
class AppConfig:
    recovery: Recovery
    strategies: tuple[Strategy, ...]
    defaults: Defaults = Defaults()


def _check_table(table, label, required, optional=()):
    if not isinstance(table, dict):
        raise ValueError(f"{label} 必须是表")
    if missing := set(required) - table.keys():
        raise ValueError(f"{label} 缺少字段 {', '.join(sorted(missing))}")
    if unknown := table.keys() - set(required) - set(optional):
        raise ValueError(f"{label} 请删除未知字段 {', '.join(sorted(unknown))}")


def _integer(label, value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{label} 需要 {minimum} 至 {maximum} 之间的整数，实际收到 {value!r}")
    return value


def option_value(name, value):
    return _integer(name, value, *OPTION_LIMITS[name])


def _window_names(values):
    if not isinstance(values, list) or not values or not all(
        isinstance(name, str) and name.strip() for name in values
    ):
        raise ValueError('defaults.window_names 需要非空的窗口标题数组，例如 ["蔚蓝档案"]')
    return tuple(name.strip() for name in values)


def schedule_order(values):
    if not isinstance(values, (list, tuple)) or not values:
        raise ValueError("schedule_locations 需要非空的地点编号数组，例如 [2, 1]")
    locations = tuple(_integer("schedule_locations", value, 1, len(SCHEDULE_NAMES)) for value in values)
    if len(set(locations)) != len(locations):
        raise ValueError("schedule_locations 中的地点编号不能重复")
    return locations


def _recovery(table):
    _check_table(table, "recovery", {field.name for field in fields(Recovery)})
    for name, value in table.items():
        if name == "continue_on_failure":
            if type(value) is not bool:
                raise ValueError("recovery.continue_on_failure 必须为 true 或 false")
            continue
        minimum = 0 if name.endswith("retries") or name == "focus_timeout" else 1
        maximum = 5 if name.endswith("retries") else 300
        _integer(f"recovery.{name}", value, minimum, maximum)
    return Recovery(**table)


def _strategy(index, row):
    label = f"第 {index} 项"
    common = {"name", "kind"}
    _check_table(row, label, common, {"per_stage", "stages", "weights"})
    name = row["name"]
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"{label} name 需要非空字符串")
    if row["kind"] == FixedStrategy.kind:
        _check_table(row, label, common | {"per_stage"})
        return FixedStrategy(name.strip(), _integer(f"{label} per_stage", row["per_stage"], 1, 99))
    if row["kind"] != WeightedStrategy.kind:
        raise ValueError(f"{label} kind 必须为 fixed 或 weighted")
    _check_table(row, label, common | {"stages", "weights"})
    for key in ("stages", "weights"):
        values = row[key]
        if not isinstance(values, list) or not values:
            raise ValueError(f"{label} {key} 需要非空的正整数数组，实际收到 {values!r}")
        for value in values:
            _integer(f"{label} {key}", value, 1, 99)
    stages, weights = row["stages"], row["weights"]
    if len(stages) != len(weights):
        raise ValueError(f"{label} stages 有 {len(stages)} 关，weights 需要对应的 {len(stages)} 个权重")
    if any(b <= a for a, b in pairwise(stages)):
        raise ValueError(f"{label} stages 需要从小到大填写且不能重复，实际收到 {stages!r}")
    return WeightedStrategy(name.strip(), tuple(zip(stages, weights, strict=True)))


def _legacy_rows(table):
    _check_table(table, "strategy", {"fixed", "weighted"})
    _check_table(table["fixed"], "strategy.fixed", {"per_stage"})
    _check_table(table["weighted"], "strategy.weighted", {"stages", "weights"})
    return [
        {"kind": "fixed", "name": "日常定量", **table["fixed"]},
        {"kind": "weighted", "name": "活动优先", **table["weighted"]},
    ]


def _ensure_local_config(path: Path):
    if path.exists():
        return
    data = (ROOT / "config.toml.example").read_bytes()
    try:
        with path.open("xb") as f:
            f.write(data)
    except FileExistsError:
        # 另一个进程已创建配置，继续读取它写入的文件。
        pass


def load(path=None) -> AppConfig:
    try:
        if path is None:
            path = ROOT / "config.toml"
            _ensure_local_config(path)
        with Path(path).open("rb") as f:
            config = tomllib.load(f)
        _check_table(config, "配置", {"recovery"}, {"defaults", "strategy", "strategies"})
        recovery = _recovery(config["recovery"])
        defaults = config.get("defaults", {})
        _check_table(defaults, "defaults", (), {field.name for field in fields(Defaults)})
        for name, value in defaults.items():
            if name == "schedule_locations":
                defaults[name] = schedule_order(value)
            elif name == "window_names":
                defaults[name] = _window_names(value)
            else:
                option_value(name, value)

        rows = config.get("strategies")
        if "strategy" in config:
            if rows is not None:
                raise ValueError("旧版 [strategy.*] 与 [[strategies]] 不能同时使用")
            rows = _legacy_rows(config["strategy"])
        if not isinstance(rows, list) or not rows:
            raise ValueError("请至少配置一项 [[strategies]]")
        strategies = tuple(_strategy(i, row) for i, row in enumerate(rows, start=1))
        if "strategy" in config:
            LOG.warning("%s 正在使用旧版策略配置，请迁移至 [[strategies]]。", path)
        return AppConfig(recovery, strategies, Defaults(**defaults))
    except (OSError, ValueError) as e:
        raise Stop(f"配置错误 {path}，{e}") from e

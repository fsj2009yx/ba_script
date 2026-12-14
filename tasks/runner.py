"""按依赖顺序调度，隔离可恢复异常和输入环境故障。"""

import time

from core.common import LOG, FocusLost, Stop
from core.config import RECOVERY
from core.logger import save_frame
from core.recovery import recover_home
from core.window import WindowError
from services.journal import SweepJournal, UncertainSweep

SWEEPS = {"bounty", "event", "defense"}


def execute_task(ui, args, stamp, step, stats):
    key, label, action = step
    before = ui.fallbacks
    for attempt in range(RECOVERY.task_retries + 1):
        LOG.info("开始 %s (%s)", label, key)
        ui.inflight = False
        ui.journal = None
        try:
            if key in SWEEPS:
                ui.journal = SweepJournal(args.log_dir, stamp, key)
                ui.journal.check()
                if ui.journal.complete():
                    ui.journal.finish()
                    stats["sweeps"][label] = ui.journal.data
                    LOG.info("上次计划已全部结算，恢复后不重复提交。")
                    return "完成（上次已结算）"
                other = {"defense": "event", "event": "defense"}.get(key)
                if other:
                    related = SweepJournal(args.log_dir, stamp, other)
                    related.check()
                    if key == "defense" and related.data and not related.complete():
                        raise UncertainSweep("活动计划尚未完成，据点防御保留体力。")
            reason = action(ui, args)
            ui.home()
            if ui.journal:
                ui.journal.finish()
                if ui.journal.data:
                    stats["sweeps"][label] = ui.journal.data
            LOG.info("完成 %s (%s)", label, key)
            if reason:
                return f"跳过（{reason}）"
            return "兜底完成" if ui.fallbacks > before else "完成"
        except (WindowError, FocusLost):
            raise
        except Stop as exc:
            pending = ui.journal and ui.journal.data.get("pending")
            LOG.warning("%s 第 %d 次异常 %s", label, attempt + 1, exc)
            if ui.client.last is not None:
                path = args.log_dir / f"{stamp}-{key}-{attempt + 1}.png"
                save_frame(ui.client.last, path)
                LOG.info("异常截图 %s", path)
            recover_home(ui)
            stats["recoveries"] += 1
            if (
                pending
                or ui.inflight
                or isinstance(exc, UncertainSweep)
                or attempt == RECOVERY.task_retries
            ):
                LOG.error("%s 未完成 %s", label, exc)
                return "失败"
            LOG.info("重新执行 %s，重试 %d/%d。", label, attempt + 1, RECOVERY.task_retries)


def run_steps(ui, args, stamp, steps):
    started = time.monotonic()
    results = {}
    stats = {"recoveries": 0, "sweeps": {}}
    event_failed = False
    try:
        for step in steps:
            key, label, _ = step
            if key == "defense" and event_failed:
                results[label] = "跳过（活动未完成，保留体力）"
                continue
            results[label] = "中止"
            result = execute_task(ui, args, stamp, step, stats)
            results[label] = result
            if result == "失败":
                event_failed |= key == "event"
                if not RECOVERY.continue_on_failure:
                    break
        return int("失败" in results.values())
    finally:
        LOG.info("日常执行报告，体力策略 %s", args.ap_strategy)
        for label, status in results.items():
            LOG.info("%s  %s", label, status)
        for label, data in stats["sweeps"].items():
            LOG.info(
                "%s  已核对次数 %s，资源 %s → %s",
                label,
                data["completed"],
                data["initial"],
                data.get("remaining", data["initial"]),
            )
        LOG.info(
            "OCR 空值或低置信 %d 次，兜底 %d 次，恢复 %d 次，耗时 %.1f 秒。",
            ui.ocr_failures,
            ui.fallbacks,
            stats["recoveries"],
            time.monotonic() - started,
        )

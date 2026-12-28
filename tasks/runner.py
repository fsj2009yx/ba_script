"""按依赖顺序调度，隔离可恢复异常和输入环境故障。"""

import time
from collections import deque

from core.common import LOG, FocusLost, Stop
from core.config import RECOVERY
from core.logger import save_frame
from core.recovery import recover_home
from core.window import WindowError
from services.journal import SweepJournal, UncertainSweep

from .arena import ArenaPause, ArenaSession

SWEEPS = {"bounty", "event", "defense"}


def cooldown_group(pending, *, event_failed=False, event_cap=None):
    """取紧随竞技场的任务，两个短任务合并，工作任务保持在最后。"""
    if not pending or pending[0][0] == "daily":
        return []
    current = pending[0][0]
    following = pending[1][0] if len(pending) > 1 else None
    if current == "defense" and event_failed:
        return []
    if current == "event" and event_cap == 0:
        # 零次活动本身不需要离开竞技场，若有据点任务则在同一段冷却中执行。
        return [pending[0], pending[1]] if following == "defense" else []
    if current == "signin" and following == "mail":
        return [pending[0], pending[1]]
    return [pending[0]]


def describe_steps(steps, *, event_cap=None):
    if not steps or steps[0][0] != "arena" or not cooldown_group(steps[1:], event_cap=event_cap):
        return " → ".join(label for _, label, _ in steps)
    pending = steps[1:]
    groups = []
    while group := cooldown_group(pending, event_cap=event_cap):
        groups.append("＋".join(label for _, label, _ in group))
        pending = pending[len(group) :]
    start = f"战术对抗赛先开战，冷却时按组穿插，清票后继续余项（{' → '.join(groups)}）"
    return " → ".join([start, *(label for _, label, _ in pending)])


def execute_task(ui, args, stamp, step, stats, *, next_task=None):
    key, label, action = step
    back_to_campaign = key == "bounty" and next_task == "arena"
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
            if key == "arena":
                reason = action(ui, args, session=stats["arena"], next_task=next_task)
                if isinstance(reason, ArenaPause):
                    LOG.info("完成 %s本段 (%s)", label, key)
                    return reason
            elif back_to_campaign:
                reason = action(ui, args, return_to_campaign=True)
            else:
                reason = action(ui, args)
            if back_to_campaign:
                ui.wait("campaign")
            else:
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
    session = ArenaSession()
    stats = {"recoveries": 0, "sweeps": {}, "arena": session}
    pending = deque(steps)
    event_failed = False
    try:
        while pending:
            step = pending.popleft()
            key, label, _ = step
            if key == "defense" and event_failed:
                results[label] = "跳过（活动未完成，保留体力）"
                continue
            group = []
            if key == "arena":
                group = cooldown_group(pending, event_failed=event_failed, event_cap=args.event_cap)
                next_task = group[0][0] if group else None
            else:
                next_task = pending[0][0] if pending else None
            results[label] = "中止"
            result = execute_task(ui, args, stamp, step, stats, next_task=next_task)
            if isinstance(result, ArenaPause):
                # 只重新排入竞技场。穿插任务仍走常规重试、结算记录和失败处理。
                pending.insert(len(group), step)
                results[label] = f"未完成（剩余 {result.remaining} 张票）"
                LOG.info(
                    "竞技场剩余 %d 张票，冷却期间执行 %s。",
                    result.remaining,
                    "、".join(task[1] for task in group),
                )
                continue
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
        if session.tickets is not None:
            LOG.info(
                "竞技场已核对 %d 场，穿插 %d 次，场内等待 %.1f 秒。",
                session.battles,
                session.breaks,
                session.waited,
            )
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

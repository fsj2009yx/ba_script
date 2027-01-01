"""扫荡确认前先落盘。余额核对成功才能记入已完成，未知结果不能自动重发。"""

import json
import os
from pathlib import Path

from core.common import LOG, Stop


class UncertainSweep(Stop):
    """当前资源的提交结果未知，暂停该资源的使用。"""


def _event_policy(policy):
    """旧版的两个编号具有固定含义。新版只比较实际执行的参数。"""
    if policy.get("strategy") == "1":
        return {**policy, "strategy": "fixed"}
    if policy.get("strategy") == "2":
        policy = {**policy, "strategy": "weighted"}
        policy.pop("fixed", None)
    return policy


class SweepJournal:
    def __init__(self, directory, stamp, task):
        self.path = Path(directory) / f"{task}-active.json"
        self.archive = Path(directory) / f"{stamp}-{task}.json"
        self.data = {}
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf8"))
                if not isinstance(self.data, dict) or self.data.get("task") != task:
                    raise ValueError("任务名称不符")
                if not all(
                    key in self.data for key in ("initial", "pending", "completed", "plan", "policy")
                ):
                    raise ValueError("记录缺少字段")
                plan, done = self.data["plan"], self.data["completed"]
                if (
                    not isinstance(plan, dict)
                    or not isinstance(done, dict)
                    or not isinstance(self.data["policy"], dict)
                    or not done.keys() <= plan.keys()
                    or any(
                        not k.isdigit() or type(n) is not int or not 0 <= n <= 2000 for k, n in plan.items()
                    )
                    or any(type(n) is not int or not 0 <= n <= plan[k] for k, n in done.items())
                ):
                    raise ValueError("计划或已完成次数无效")
            except (ValueError, TypeError) as exc:
                raise UncertainSweep(f"无法读取扫荡进度 {self.path}，{exc}") from exc
        self.task = task

    def save(self):
        temp = self.path.with_suffix(".tmp")
        with temp.open("w", encoding="utf8") as stream:
            json.dump(self.data, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(self.path)

    def check(self):
        if self.data.get("pending") is not None:
            raise UncertainSweep(f"存在未核实的扫荡 {self.data['pending']}，请核对 {self.path}。")

    def start(self, initial, plan, policy):
        self.check()
        policy = json.loads(json.dumps(policy))
        if self.data:
            previous = self.data["policy"]
            if self.task == "event":
                previous = _event_policy(previous)
            if previous != policy:
                raise UncertainSweep(f"未结束的扫荡与本次策略或关卡不同，请核对 {self.path}。")
            if not set(self.data["plan"]) <= {str(k) for k in plan}:
                raise UncertainSweep(f"上次关卡不在当前可用列表内，请核对 {self.path}。")
            self.data["policy"] = policy
            LOG.info("继续上次扫荡计划，已核对 %s。", self.data["completed"])
        else:
            self.data = {
                "task": self.task,
                "initial": initial,
                "policy": policy,
                "pending": None,
                "plan": {str(k): v for k, v in plan.items()},
                "completed": {},
            }
        return {int(k): v - self.data["completed"].get(k, 0) for k, v in self.data["plan"].items()}

    def prepare(self, stage, amount, cost, balance):
        self.check()
        key = str(stage)
        done = self.data["completed"].get(key, 0)
        if amount <= 0 or done + amount > self.data["plan"].get(key, 0):
            raise Stop("扫荡次数超出记录的预算。")
        self.data["pending"] = {"stage": stage, "amount": amount, "cost": cost, "balance": balance}
        self.save()

    def settle(self, remaining):
        entry = self.data["pending"]
        expected = entry["balance"] - entry["cost"]
        tolerance = 0 if self.task == "bounty" else 1
        if not expected <= remaining <= expected + tolerance:
            raise UncertainSweep(f"结算后余额异常，预期 {expected}，实际 {remaining}。")
        completed = self.data["completed"]
        key = str(entry["stage"])
        completed[key] = completed.get(key, 0) + entry["amount"]
        self.data.update(pending=None, remaining=remaining)
        self.save()

    def complete(self):
        return (
            bool(self.data)
            and not self.data.get("pending")
            and all(n == self.data["completed"].get(k, 0) for k, n in self.data["plan"].items())
        )

    def finish(self):
        self.check()
        if self.path.exists():
            if not self.complete():
                raise UncertainSweep(f"扫荡计划尚未完成，保留进度 {self.path}。")
            self.path.replace(self.archive)

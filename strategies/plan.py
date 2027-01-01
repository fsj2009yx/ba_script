"""一次性按可用体力生成整数扫荡计划，恢复时沿用已保存的次数。"""

from core.config import Strategy, WeightedStrategy

from .fixed import fixed_cap
from .weighted import weighted_sweep_share


def allocate(ap, costs, strategy: Strategy, *, cap=None, reserve=0) -> dict[int, int]:
    remaining = max(0, ap - reserve)
    stages = sorted(costs, reverse=True)
    weights = dict(strategy.stage_weights) if isinstance(strategy, WeightedStrategy) else None
    plan = {}
    for index, stage in enumerate(stages):
        price = costs[stage]
        available = remaining // price
        budget = available if cap is None else min(available, cap)
        if weights is not None:
            count = weighted_sweep_share(budget, [weights[s] for s in stages[index:]])
        else:
            count = fixed_cap(budget, strategy.per_stage)
        plan[stage] = count
        remaining -= count * price
        if cap is not None:
            cap -= count
    if weights is not None:
        for stage in stages:
            price = costs[stage]
            count = remaining // price
            if cap is not None:
                count = min(cap, count)
                cap -= count
            plan[stage] += count
            remaining -= count * price
    return plan

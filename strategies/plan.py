"""一次性按可用体力生成整数扫荡计划，恢复时沿用已保存的次数。"""

from .fixed import fixed_cap
from .weighted import weighted_sweep_share


def allocate(ap, costs, weights, *, weighted, cap=None, reserve=0):
    remaining = max(0, ap - reserve)
    stages = list(costs)
    plan = {}
    for index, stage in enumerate(stages):
        price = costs[stage]
        available = remaining // price
        budget = available if cap is None else min(available, cap)
        if weighted:
            count = weighted_sweep_share(budget, [weights[s] for s in stages[index:]])
        else:
            count = fixed_cap(budget)
        plan[stage] = count
        remaining -= count * price
        if cap is not None:
            cap -= count
    if weighted:
        for stage, price in costs.items():
            count = remaining // price
            if cap is not None:
                count = min(cap, count)
                cap -= count
            plan[stage] += count
            remaining -= count * price
    return plan

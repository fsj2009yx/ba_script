"""编号只用于本次选择，执行和断点恢复依赖实际策略参数。"""

from core.common import Stop
from core.config import FixedStrategy, Strategy


def build_catalog(strategies) -> dict[str, Strategy]:
    return {str(index): strategy for index, strategy in enumerate(strategies, start=1)}


def describe_strategy(strategy: Strategy, event_stage=0):
    if isinstance(strategy, FixedStrategy):
        target = f"第 {event_stage} 关" if event_stage else "倒数三关各"
        rule = f"{target}最多扫荡 {strategy.per_stage} 次"
    elif event_stage or len(strategy.stage_weights) == 1:
        stage = event_stage or strategy.stage_weights[0][0]
        rule = f"活动只扫第 {stage} 关"
    else:
        stages = "/".join(str(stage) for stage, _ in strategy.stage_weights)
        weights = "∶".join(str(weight) for _, weight in strategy.stage_weights)
        rule = f"{stages} 关按 {weights} 分配"
    return f"{strategy.name} · {rule}"


def strategy_menu(catalog, event_stage=0):
    return "\n".join(
        f"{key}. {describe_strategy(strategy, event_stage)}" for key, strategy in catalog.items()
    )


def select_ap_strategy(args, steps):
    if args.ap_strategy is not None:
        return args.ap_strategy
    catalog = args.catalog
    if args.dry_run or args.event_cap == 0 or all(key != "event" for key, _, _ in steps):
        return next(iter(catalog))
    print(strategy_menu(catalog, args.event_stage))
    choices = " / ".join(catalog)
    while True:
        try:
            selected = input(f"请选择体力分配策略（{choices}） ").strip()
        except EOFError as error:
            raise Stop(f"未读取到策略编号。可用 --ap-strategy 指定编号（{choices}）。") from error
        if selected in catalog:
            return selected
        print(f"请输入有效的策略编号（{choices}）。")

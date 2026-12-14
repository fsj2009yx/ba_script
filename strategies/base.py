from core.common import Stop
from core.config import FIXED, WEIGHTS

AP_STRATEGIES = {
    "1": f"活动倒数三关各扫荡 {FIXED} 次，剩余体力打据点防御",
    "2": f"体力优先供活动倒数三关，按关卡号从小到大约 {':'.join(map(str, reversed(WEIGHTS.values())))}，余量打据点防御",
}


def select_ap_strategy(args, steps):
    if args.ap_strategy is not None:
        return args.ap_strategy
    if args.dry_run or args.event_cap == 0 or all(key != "event" for key, _, _ in steps):
        return "1"
    for key, text in AP_STRATEGIES.items():
        print(f"{key}. {text}")
    while True:
        try:
            selected = input("请选择体力分配策略（1 / 2）：").strip()
        except EOFError as error:
            raise Stop("未读取到策略编号。可通过 --ap-strategy 1 或 2 指定。") from error
        if selected in AP_STRATEGIES:
            return selected
        print("请输入 1 或 2。")

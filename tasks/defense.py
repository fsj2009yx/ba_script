from core.common import LOG, Stop
from services.stages import choose_stage, wait_stage
from services.stamina import AP_HOME
from services.sweep import stage_price, sweep_ap_stage


def defense(ui, args):
    frame = ui.home()
    ap, _ = ui.ratio(frame, AP_HOME)
    if ap <= args.reserve_ap:
        LOG.info("剩余行动点 %d，已到预留值 %d。", ap, args.reserve_ap)
        return "已到预留值"
    ui.route("common.campaign")
    ui.route("defense.open")
    selected, frame = choose_stage(ui, "defense_list")
    if selected is None:
        raise Stop("未找到三星可扫荡的据点防御关卡。")
    stage, point = selected
    LOG.info("据点防御选择最高三星第 %02d 关。", stage)
    ui.press(frame, "defense_list", point)
    wait_stage(ui, "defense_detail", stage)
    ap, _, price = stage_price(ui, "defense_detail", stage)
    count = max(0, ap - args.reserve_ap) // price if price else 0
    policy = {"stage": stage, "price": price, "reserve": args.reserve_ap}
    plan = ui.journal.start(ap, {stage: count}, policy)
    swept = sweep_ap_stage(ui, args, "defense_detail", "据点防御", stage, plan[stage], price)
    ui.travel("defense_detail", (1128, 140), "defense_list", back=True)
    ui.lobby("defense_list")
    if not swept:
        return "剩余体力或可扫荡次数不足"

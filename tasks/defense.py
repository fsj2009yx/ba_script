from core.common import LOG, Stop
from services.stages import choose_stage, wait_stage
from services.stamina import AP_HOME
from services.sweep import sweep_ap_stage


def defense(ui, args):
    frame = ui.home()
    ap, _ = ui.ratio(frame, AP_HOME)
    if ap <= args.reserve_ap:
        LOG.info("剩余行动点 %d，已到预留值 %d。", ap, args.reserve_ap)
        return
    ui.start((1190, 643), (722, 509), "commission")
    ui.travel("commission", (929, 205), "defense_list")
    selected, frame = choose_stage(ui, "defense_list")
    if selected is None:
        raise Stop("未找到三星可扫荡的据点防御关卡。")
    stage, point = selected
    LOG.info("据点防御选择最高三星第 %02d 关。", stage)
    ui.press(frame, "defense_list", point)
    wait_stage(ui, "defense_detail", stage)
    sweep_ap_stage(ui, args, "defense_detail", "据点防御", stage)
    ui.travel("defense_detail", (1128, 140), "defense_list", back=True)
    ui.lobby("defense_list")

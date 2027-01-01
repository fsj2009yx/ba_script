from core.common import LOG, Stop
from core.config import BOUNTY_NAMES
from services.stages import highest_starred, wait_stage
from services.sweep import confirm_sweep, wait_sweep_amount


def bounty(ui, args, *, return_to_campaign=False):
    leave = ui.back_to_campaign if return_to_campaign else ui.lobby
    ui.open_campaign()
    ui.route("bounty.open")
    _, frame = ui.wait("bounty")
    tickets = ui.remaining(frame, "bounty", (152, 88, 197, 116))
    if tickets == 0:
        leave("bounty")
        return "悬赏券已清零"
    ui.scroll(frame, "bounty", (907, 400), 18)
    _, frame = ui.wait("bounty")
    name = BOUNTY_NAMES[args.bounty_area - 1]
    y = 183 + 122 * (args.bounty_area - 1)
    actual = ui.read(frame, (1152, y - 20, 1227, y + 20))
    if actual != name:
        raise Stop(f"悬赏第 {args.bounty_area} 区应为「{name}」，实际读到 {actual!r}。")
    ui.press(frame, "bounty", (907, y + 12))
    _, frame = ui.wait("bounty_list")
    ui.scroll(frame, "bounty_list", (973, 466), -16)
    _, frame = ui.wait("bounty_list")
    stage, point = highest_starred(ui, frame, "bounty_list")
    LOG.info("悬赏通缉选择第 %d 区「%s」的第 %d 关。", args.bounty_area, name, stage)
    ui.press(frame, "bounty_list", point)
    wait_stage(ui, "bounty_detail", stage)
    _, frame = ui.wait("bounty_detail")
    if tickets > 1:
        ui.press(frame, "bounty_detail", (1083, 302))
    wait_sweep_amount(ui, "bounty_detail", tickets)
    LOG.info("已核对悬赏扫荡次数 %d。", tickets)
    ui.journal.start(tickets, {stage: tickets}, {"area": args.bounty_area, "stage": stage})
    confirm_sweep(ui, "bounty_detail", tickets, "悬赏通缉挑战券", tickets, stage, tickets)
    frame = ui.travel("bounty_detail", (1128, 141), "bounty_list", back=True)
    remaining, _ = ui.ratio(frame, (279, 182, 324, 209))
    ui.journal.settle(remaining)
    if remaining != 0:
        raise Stop(f"悬赏券剩余 {remaining} 张。")
    LOG.info("悬赏通缉共扫荡 %d 次。", tickets)
    leave("bounty_list")

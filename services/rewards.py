from core.common import Stop


def claim_rewards(ui, page, button, point):
    for claimed in range(8):
        _, frame = ui.wait(page, timeout=18)
        if not ui.has(frame, button):
            return claimed
        ui.accept(frame, button, point)
        ui.wait("reward", timeout=16, dismiss=False)
        ui.wait(page, timeout=20)
    raise Stop(f"{page} 的领取按钮连续出现。")

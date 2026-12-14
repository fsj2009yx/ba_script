from core.common import LOG, Stop


def mail(ui, args):
    ui.start((1155, 36))
    for _ in range(3):
        _, frame = ui.wait("mail")
        remaining, _ = ui.ratio(frame, (1154, 61, 1240, 92))
        if remaining == 0:
            LOG.info("邮箱未领取邮件为 0。")
            ui.lobby("mail")
            return
        _, frame = ui.wait("mail_claim", timeout=10)
        LOG.info("领取前邮箱已有 %d 封未领取邮件。", remaining)
        ui.accept(frame, "mail_claim", (1135, 669))
        ui.wait("reward", timeout=15, dismiss=False)
        ui.click("reward", ui.overlays["reward"])
    raise Stop("邮件仍显示可领取，请检查邮箱。")

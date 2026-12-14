from core.common import LOG, Stop


def mail(ui, args):
    ui.route("mail.open")
    for attempt in range(3):
        _, frame = ui.wait("mail")
        try:
            remaining = ui.remaining(frame, "mail", (1154, 61, 1240, 92))
        except Stop:
            if not ui.has(frame, "mail_claim"):
                raise
            ui.route("mail.collect", fallback=True)
            ui.click("reward", ui.overlays["reward"])
            continue
        if remaining == 0:
            LOG.info("邮箱未领取邮件为 0。")
            ui.lobby("mail")
            return '邮箱已空' if attempt == 0 else None
        _, frame = ui.wait("mail_claim", timeout=10)
        LOG.info("领取前邮箱已有 %d 封未领取邮件。", remaining)
        ui.accept(frame, "mail_claim", (1135, 669))
        ui.wait("reward", timeout=15, dismiss=False)
        ui.click("reward", ui.overlays["reward"])
    raise Stop("邮件仍显示可领取，请检查邮箱。")

def signin(ui, args):
    frame = ui.route("signin.open")
    if ui.has(frame, "signin_claim"):
        ui.accept(frame, "signin_claim", (1147, 674))
        ui.wait("signin_special")
    ui.lobby("signin_special")

def signin(ui, args):
    ui.start((222, 135))
    frame = ui.travel("signin", (108, 215), "signin_special")
    if ui.has(frame, "signin_claim"):
        ui.accept(frame, "signin_claim", (1147, 674))
        ui.wait("signin_special")
    ui.lobby("signin_special")

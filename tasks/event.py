import cv2

from core.common import LOG, ScreenTimeout, Stop
from core.ocr import crop
from services.stages import choose_stage, detail_number, read_event_rows, wait_stage
from services.stamina import wait_ap
from services.sweep import sweep_ap_stage
from strategies.fixed import EVENT_SWEEPS_PER_STAGE, fixed_cap
from strategies.weighted import EVENT_WEIGHTED_STAGES

EVENT_STAGE_COUNT = 3


def event_tail(ui):
    _, frame = ui.wait("event_quests")
    previous = ()
    for _ in range(4):
        ui.scroll(frame, "event_quests", (984, 469), -18)
        _, frame = ui.wait("event_quests")
        rows = read_event_rows(ui, frame)[-EVENT_STAGE_COUNT:]
        tail = tuple(stage for _, stage in rows)
        if tail == previous and len(tail) == EVENT_STAGE_COUNT and all(
            after == before + 1 for before, after in zip(tail, tail[1:])
        ):
            return tuple(reversed(tail)), {stage: (1124, y) for y, stage in rows}
        previous = tail
    raise Stop(f"未能核对活动倒数 {EVENT_STAGE_COUNT} 关，最后识别到 {previous}。")


def event_detail_stars(frame):
    # Each mission objective has a gold star when completed, even below the AP cost.
    strip = cv2.cvtColor(crop(frame.pixels, (153, 352, 178, 447)), cv2.COLOR_BGR2HSV)
    gold = cv2.inRange(strip, (14, 90, 145), (38, 255, 255))
    return sum(cv2.countNonZero(gold[y:y + 29]) >= 55 for y in (0, 33, 66))


def open_event_stage(ui, stage, current, point):
    if current == stage:
        return
    if current == stage + 1:
        _, frame = ui.wait("event_detail")
        ui.key(frame, "event_detail", "Left")
        try:
            wait_stage(ui, "event_detail", stage)
        except ScreenTimeout:
            _, frame = ui.wait("event_detail")
            if detail_number(ui, frame) != current:
                raise
        else:
            return
    if current is None:
        _, frame = ui.wait("event_quests")
    else:
        ui.travel("event_detail", (1128, 140), "event_quests", back=True)
        selected, frame = choose_stage(ui, "event_quests", stage)
        if selected is None:
            raise Stop(f"无法重新定位活动第 {stage:02d} 关。")
        _, point = selected
    path = f"event.{stage}"
    if (stage in EVENT_WEIGHTED_STAGES and ui.has(frame, f"row_{stage}")
            and point == ui.routes.point(path)):
        ui.route(path)
    else:
        ui.press(frame, "event_quests", point)
    wait_stage(ui, "event_detail", stage)


def event(ui, args):
    if args.event_cap == 0:
        LOG.info("活动扫荡次数上限为 0，本次不分配行动点。")
        return "活动次数上限为 0"
    home = ui.home()
    event_hint = ui.has(home, "home_event_hint")
    campaign = ui.route("common.campaign")
    recognized = ui.has(campaign, "event_badge")
    if not recognized and not event_hint and not ui.locate(
            campaign, "event_countdown", (22, 92, 183, 125)):
        try:
            ui.wait("event_badge", timeout=4)
            recognized = True
        except ScreenTimeout:
            if not ui.read(campaign, (22, 92, 183, 125)):
                raise Stop("无法区分活动入口缺失和 OCR 故障，保留体力。")
            LOG.info("业务区未找到进行中的限时活动。")
            ui.lobby("campaign")
            return "当前无活动"
    ui.route("event.open", fallback=not recognized)
    weighted = args.ap_strategy == "2"
    if args.event_stage:
        selected, _ = choose_stage(ui, "event_quests", args.event_stage)
        if selected is None:
            raise Stop(f"未定位到活动第 {args.event_stage:02d} 关。")
        stage, point = selected
        targets = (stage,)
        points = {stage: point}
    else:
        targets, points = event_tail(ui)
        if weighted and targets != tuple(EVENT_WEIGHTED_STAGES):
            raise Stop(f"策略 2 需要确认活动第 10、11、12 关，当前识别到 {tuple(reversed(targets))}。")

    eligible = {}
    current = None
    for stage in targets:
        try:
            open_event_stage(ui, stage, current, points[stage])
        except ScreenTimeout:
            if weighted or args.event_stage:
                raise
            state, frame = ui.wait("event_detail", "event_quests", timeout=5)
            current = detail_number(ui, frame) if state == "event_detail" else None
            if current != stage:
                LOG.warning("活动第 %02d 关无法进入详情，跳过该关。", stage)
                continue
        current = stage
        _, frame = ui.wait("event_detail")
        stars = event_detail_stars(frame)
        LOG.info("活动第 %02d 关详情确认 %d/3 星。", stage, stars)
        if stars == 3:
            eligible[stage] = EVENT_WEIGHTED_STAGES[stage] if weighted and not args.event_stage else 1
        elif weighted or args.event_stage:
            raise Stop(f"活动第 {stage:02d} 关未确认三星，尚未提交活动扫荡。")
        else:
            LOG.warning("活动第 %02d 关未确认达到三星，跳过该关。", stage)
    if weighted:
        LOG.info("活动扫荡权重 %s。", "，".join(
            f"第 {stage:02d} 关 ×{weight}" for stage, weight in reversed(eligible.items())
        ) or "无可扫荡关卡")
    else:
        LOG.info("活动扫荡计划 %s，各最多 %d 次。",
                 " → ".join(f"{stage:02d}" for stage in eligible) or "无可扫荡关卡",
                 EVENT_SWEEPS_PER_STAGE)

    total = 0
    costs = {}
    weights = tuple(eligible.values())
    for index, stage in enumerate(eligible):
        cap = None if args.event_cap is None else args.event_cap - total
        if cap == 0:
            break
        if not weighted:
            cap = fixed_cap(cap)
        open_event_stage(ui, stage, current, points[stage])
        current = stage
        swept, cost = sweep_ap_stage(ui, args, "event_detail", "活动", stage, cap=cap,
                                     weights=weights[index:] if weighted else ())
        total += swept
        if weighted and cost is not None:
            costs[stage] = cost

    if costs:
        _, ap, _ = wait_ap(ui, "event_detail")
        # 不同关卡单价可能不同，将仍买得起活动扫荡的体力用完。
        for stage, cost in costs.items():
            cap = None if args.event_cap is None else args.event_cap - total
            if cap == 0:
                break
            if ap - args.reserve_ap < cost:
                continue
            LOG.info("剩余行动点可用于活动第 %02d 关，继续扫荡。", stage)
            open_event_stage(ui, stage, current, points[stage])
            current = stage
            swept, _ = sweep_ap_stage(ui, args, "event_detail", "活动", stage, cap=cap)
            total += swept
            _, ap, _ = wait_ap(ui, "event_detail")

    if current is not None:
        ui.travel("event_detail", (1128, 140), "event_quests", back=True)
    LOG.info("活动合计扫荡 %d 次。", total)
    ui.lobby("event_quests")

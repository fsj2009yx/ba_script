import itertools

import cv2

from core.common import LOG, ScreenTimeout, Stop
from core.config import EVENT_STAGE_COUNT, FixedStrategy, WeightedStrategy
from core.ocr import crop
from services.stages import choose_stage, detail_number, event_row_matches, read_event_rows, wait_stage
from services.sweep import stage_price, sweep_ap_stage
from strategies.plan import allocate


def event_tail(ui):
    _, frame = ui.wait("event_quests")
    previous = ()
    for _ in range(4):
        ui.scroll(frame, "event_quests", (984, 469), -18)
        _, frame = ui.wait("event_quests")
        rows = read_event_rows(ui, frame)[-EVENT_STAGE_COUNT:]
        tail = tuple(stage for _, stage in rows)
        if (
            tail == previous
            and len(tail) == EVENT_STAGE_COUNT
            and all(after == before + 1 for before, after in itertools.pairwise(tail))
        ):
            return tuple(reversed(tail)), {stage: (1124, y) for y, stage in rows}
        previous = tail
    raise Stop(f"未能核对活动倒数 {EVENT_STAGE_COUNT} 关，最后识别到 {previous}。")


def event_detail_stars(frame):
    # Each mission objective has a gold star when completed, even below the AP cost.
    strip = cv2.cvtColor(crop(frame.pixels, (153, 352, 178, 447)), cv2.COLOR_BGR2HSV)
    gold = cv2.inRange(strip, (14, 90, 145), (38, 255, 255))
    return sum(cv2.countNonZero(gold[y : y + 29]) >= 55 for y in (0, 33, 66))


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
    if current is not None:
        ui.travel("event_detail", (1128, 140), "event_quests", back=True)
        point = None  # 返回列表后滚动位置可能变化
    if point is None:
        selected, frame = choose_stage(ui, "event_quests", stage)
        if selected is None or selected[0] != stage:
            raise Stop(f"未定位到活动第 {stage:02d} 关。")
        _, point = selected
    else:
        _, frame = ui.wait("event_quests")
    path = f"event.{stage}"
    if event_row_matches(ui, frame, stage) and point == ui.routes.point(path):
        ui.route(path)
    else:
        ui.press(frame, "event_quests", point)
    wait_stage(ui, "event_detail", stage)


def event_targets(ui, strategy, requested):
    """单关只覆盖本次执行，不修改配置和下次重试的输入。"""
    if requested:
        selected, _ = choose_stage(ui, "event_quests", requested)
        if selected is None or selected[0] != requested:
            raise Stop(f"未定位到活动第 {requested:02d} 关。")
        if isinstance(strategy, WeightedStrategy):
            strategy = WeightedStrategy(strategy.name, ((requested, 1),))
        return strategy, (requested,), {requested: selected[1]}

    targets, points = event_tail(ui)
    if isinstance(strategy, WeightedStrategy):
        expected = tuple(stage for stage, _ in strategy.stage_weights)
        if targets[::-1] != expected:
            raise Stop(f"策略「{strategy.name}」需要确认活动关卡 {expected}，当前识别到 {targets[::-1]}。")
    return strategy, targets, points


def event(ui, args):
    if args.event_cap == 0:
        LOG.info("活动扫荡次数上限为 0，本次不分配行动点。")
        return "活动次数上限为 0"
    home = ui.home()
    event_hint = ui.has(home, "home_event_hint")
    campaign = ui.route("common.campaign")
    recognized = ui.has(campaign, "event_badge")
    if not recognized and not event_hint and not ui.locate(campaign, "event_countdown", (22, 92, 183, 125)):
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
    strategy, targets, points = event_targets(ui, args.strategy, args.event_stage)
    weighted = isinstance(strategy, WeightedStrategy)
    weights = dict(strategy.stage_weights) if weighted else dict.fromkeys(targets, 1)

    eligible = {}
    costs = {}
    ap = 0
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
            ap, _, price = stage_price(ui, "event_detail", stage)
            if price:
                costs[stage] = price
            eligible[stage] = weights[stage]
        elif weighted or args.event_stage:
            raise Stop(f"活动第 {stage:02d} 关未确认三星，尚未提交活动扫荡。")
        else:
            LOG.warning("活动第 %02d 关未确认达到三星，跳过该关。", stage)
    if weighted:
        LOG.info(
            "活动扫荡权重 %s。",
            "，".join(f"第 {stage:02d} 关 ×{weight}" for stage, weight in reversed(eligible.items()))
            or "无可扫荡关卡",
        )
    else:
        LOG.info(
            "活动扫荡计划 %s，各最多 %d 次。",
            " → ".join(f"{stage:02d}" for stage in eligible) or "无可扫荡关卡",
            strategy.per_stage,
        )

    if weighted and costs and len(costs) != len(eligible):
        raise Stop("部分活动关卡无法核对单价，保留体力。")
    plan = allocate(ap, costs, strategy, cap=args.event_cap, reserve=args.reserve_ap)
    policy = {
        "strategy": strategy.kind,
        "stages": eligible,
        "costs": costs,
        "cap": args.event_cap,
        "reserve": args.reserve_ap,
    }
    if isinstance(strategy, FixedStrategy):
        policy["fixed"] = strategy.per_stage
    plan = ui.journal.start(ap, plan, policy)
    LOG.info("活动剩余扫荡计划 %s，当前体力 %d。", plan, ap)
    total = 0
    for stage, amount in plan.items():
        if not amount:
            continue
        open_event_stage(ui, stage, current, points[stage])
        current = stage
        total += sweep_ap_stage(ui, args, "event_detail", "活动", stage, amount, costs[stage])

    if current is not None:
        ui.travel("event_detail", (1128, 140), "event_quests", back=True)
    LOG.info("活动合计扫荡 %d 次。", total)
    ui.lobby("event_quests")
    if not total and not ui.journal.data.get("completed"):
        return "无可分配的扫荡次数"

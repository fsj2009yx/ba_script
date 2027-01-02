"""蔚蓝档案 Windows 客户端日常，适用于简体中文界面。

在游戏大厅启动。--dry-run 检查界面和执行顺序，--only 用于选跑模块。
战术对抗赛优先开战，冷却期间穿插其它日常，资源入账后再分配体力。
启动时按 config.toml 的顺序选择体力策略，活动余量用于最高三星据点防御。
扫荡用 F 打开确认，Enter 确认与结算，Esc 返回，活动详情可用左方向键切关。
工作任务的领取放在最后。
界面模板和匹配区域位于assets/ba_ui.npz。
"""

import argparse
import sys
from pathlib import Path

import win32gui

from core.capture import Client
from core.common import LOG, ROOT, Stop
from core.config import BOUNTY_NAMES, SCHEDULE_NAMES, load, option_value, schedule_order
from core.logger import init_logging, save_frame
from core.navigator import UI
from core.window import KERNEL32
from services.stamina import AP_HOME
from strategies.base import build_catalog, describe_strategy, select_ap_strategy, strategy_menu
from tasks.base import STEPS
from tasks.runner import describe_steps, run_steps


def bounded_int(name):
    def parse(value):
        try:
            return option_value(name, int(value))
        except ValueError as error:
            raise argparse.ArgumentTypeError(str(error)) from error

    return parse


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "蔚蓝档案 Windows 客户端日常。命令行选项优先于 config.toml。\n"
            "缺少 config.toml 时，脚本会从 config.toml.example 自动生成。"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    try:
        config = load()
    except Stop as error:
        parser.error(str(error))
    catalog = build_catalog(config.strategies)
    parser.epilog = "体力策略（按配置顺序编号）\n" + strategy_menu(catalog)
    parser.epilog += "\n\n游戏窗口完整标题（忽略大小写）\n" + "、".join(config.defaults.window_names)
    parser.set_defaults(catalog=catalog, recovery=config.recovery, **vars(config.defaults))
    parser.add_argument(
        "--only", nargs="+", choices=[key for key, _, _ in STEPS], help="只执行所列模块，仍按日常顺序运行"
    )
    parser.add_argument("--ap-strategy", choices=tuple(catalog), help="预选体力策略，编号见下方列表")
    options = {
        "event_stage": "只扫指定活动关卡，0 表示按策略选关",
        "event_cap": "活动总次数上限，0 表示跳过活动",
        "reserve_ap": "预留行动点",
        "bounty_area": "悬赏区域，" + "、".join(f"{i} {name}" for i, name in enumerate(BOUNTY_NAMES, 1)),
        "arena_row": "挑战竞技场列表中的第几名对手",
    }
    for name, description in options.items():
        value = getattr(config.defaults, name)
        default = "不限" if value is None else value
        parser.add_argument(
            "--" + name.replace("_", "-"), type=bounded_int(name), help=f"{description}，默认 {default}"
        )
    order = " ".join(map(str, config.defaults.schedule_locations))
    parser.add_argument(
        "--schedule-locations", nargs="+", type=int, metavar="N",
        help=f"日程只尝试指定地点（1 至 {len(SCHEDULE_NAMES)}，按顺序且不重复），默认 {order}",
    )
    parser.add_argument("--window", help="本次用完整标题或唯一标题片段覆盖配置中的 window_names")
    parser.add_argument("--record", action="store_true", help="本地记录脚本输入及操作前后画面")
    parser.add_argument("--dry-run", action="store_true", help="只验证大厅和显示执行顺序，不发送输入")
    parser.add_argument("--log-dir", type=Path, default=ROOT / "logs", help="保存执行记录和失败截图的目录")
    args = parser.parse_args(argv)
    if args.window is not None and not args.window.strip():
        parser.error("--window 需要非空的窗口标题或唯一标题片段")
    try:
        args.schedule_locations = schedule_order(args.schedule_locations)
    except ValueError as error:
        parser.error(f"--schedule-locations {error}")
    return args


def main(argv=None):
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = parse_args(argv)
    stamp = init_logging(args)
    steps = [step for step in STEPS if args.only is None or step[0] in args.only]
    LOG.info("操作拓扑 %s", describe_steps(steps, event_cap=args.event_cap))
    if any(key == "schedule" for key, _, _ in steps):
        LOG.info("日程地点顺序 %s。", " → ".join(map(str, args.schedule_locations)))
    if any(key == "bounty" for key, _, _ in steps):
        LOG.info("悬赏通缉区域 %d，选择最高三星关。", args.bounty_area)
    mutex = KERNEL32.CreateMutexW(None, False, "Local\\BlueArchiveDailyScript")
    if not mutex:
        LOG.error("无法创建运行锁。")
        return 2
    already_running = KERNEL32.GetLastError() == 183
    client = None
    try:
        if already_running:
            raise Stop("已有一份日常脚本正在运行。")
        args.ap_strategy = select_ap_strategy(args, steps)
        args.strategy = args.catalog[args.ap_strategy]
        if any(key == "event" for key, _, _ in steps):
            LOG.info(
                "体力策略 %s。%s。预留 %d，活动总次数上限 %s。",
                args.ap_strategy,
                describe_strategy(args.strategy, args.event_stage),
                args.reserve_ap,
                args.event_cap if args.event_cap is not None else "不限",
            )
        client = Client(
            args.window,
            window_names=args.window_names,
            focus_timeout=0 if args.dry_run else args.recovery.focus_timeout,
        )
        client.focus(allow_switch=not args.dry_run)
        ui = UI(client, args.recovery)
        if args.dry_run:
            frame = ui.wait("home", timeout=5, dismiss=False)[1]
            ap, limit = ui.ratio(frame, AP_HOME)
            LOG.info("大厅识别成功，体力 %d/%d。", ap, limit)
            return 0
        if args.record:
            from tools.recorder import Recorder

            ui.recorder = Recorder(args.log_dir / f"{stamp}-trace")
        ui.startup()
        code = run_steps(ui, args, stamp, steps)
        LOG.info("运行结束。")
        return code
    except (Stop, KeyboardInterrupt, OSError, win32gui.error) as exc:
        LOG.error("已停止 %s", exc)
        if client is not None and client.last is not None:
            path = args.log_dir / f"{stamp}-stop.png"
            save_frame(client.last, path)
            LOG.info("最后识别画面 %s", path)
        return 1
    finally:
        KERNEL32.CloseHandle(mutex)


if __name__ == "__main__":
    raise SystemExit(main())

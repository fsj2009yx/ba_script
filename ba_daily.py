"""蔚蓝档案 Windows 客户端日常，适用于简体中文界面。

在游戏大厅启动。--dry-run 检查界面和执行顺序，--only 用于选跑模块。
签到、邮件、咖啡厅先处理资源入账，日程与两类挑战分别清票。
启动时选择活动倒数三关各扫荡四次，或按 1:1:2 优先分配体力，余量用于最高三星据点防御。
扫荡用 F 打开确认，Enter 确认与结算，Esc 返回，活动详情可用左方向键切关。
工作任务的领取放在最后。
界面模板和匹配区域位于assets/ba_ui.npz。
"""

import argparse
from pathlib import Path
import sys

import win32gui

from core.capture import Client
from core.common import LOG, ROOT, Stop
from core.logger import init_logging, save_frame
from core.navigator import UI
from core.window import KERNEL32
from core.config import RECOVERY
from services.stamina import AP_HOME
from strategies.base import AP_STRATEGIES, select_ap_strategy
from tasks.base import STEPS


def bounded_int(minimum, maximum):
    def parse(value):
        number = int(value)
        if not minimum <= number <= maximum:
            raise argparse.ArgumentTypeError(f"应在 {minimum} 至 {maximum} 之间")
        return number
    return parse


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="蔚蓝档案 Windows 客户端日常。启动时选择活动和据点防御的体力分配策略。",
    )
    parser.add_argument("--only", nargs="+", choices=[key for key, _, _ in STEPS],
                        help="只执行所列模块，仍按日常顺序运行")
    parser.add_argument("--ap-strategy", choices=tuple(AP_STRATEGIES),
                        help="预选体力策略，1 为各 4 次，2 为活动优先按比例分配")
    parser.add_argument("--event-stage", type=bounded_int(0, 99), default=0,
                        help="单独扫荡指定活动关卡，0 表示选择活动倒数三关")
    parser.add_argument("--event-cap", type=bounded_int(0, 99),
                        help="限制活动总扫荡次数，默认按所选体力策略执行")
    parser.add_argument("--reserve-ap", type=bounded_int(0, 999), default=0,
                        help="预留行动点，默认 0")
    parser.add_argument("--bounty-area", type=bounded_int(1, 5), default=1,
                        help="悬赏共享票券投向第几个区域，默认 1 公路")
    parser.add_argument("--arena-row", type=bounded_int(1, 3), default=3,
                        help="默认挑战竞技场列表第 3 个对手")
    parser.add_argument("--window", help="游戏窗口的标题或唯一标题片段")
    parser.add_argument("--record", action="store_true", help="本地记录脚本输入及操作前后画面")
    parser.add_argument("--dry-run", action="store_true", help="只验证大厅和显示执行顺序，不发送输入")
    parser.add_argument("--log-dir", type=Path, default=ROOT / "logs", help="保存执行记录和失败截图的目录")
    return parser.parse_args(argv)


def main(argv=None):
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = parse_args(argv)
    stamp = init_logging(args)
    steps = [step for step in STEPS if args.only is None or step[0] in args.only]
    LOG.info("操作拓扑 %s", " → ".join(label for _, label, _ in steps))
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
        if any(key == "event" for key, _, _ in steps):
            LOG.info("体力策略 %s。%s。预留 %d，活动总次数上限 %s。",
                     args.ap_strategy, AP_STRATEGIES[args.ap_strategy], args.reserve_ap,
                     args.event_cap if args.event_cap is not None else "不限")
        client = Client(args.window, focus_timeout=0 if args.dry_run else RECOVERY.focus_timeout)
        client.focus(allow_switch=not args.dry_run)
        ui = UI(client)
        if args.dry_run:
            frame = ui.wait("home", timeout=5, dismiss=False)[1]
            ap, limit = ui.ratio(frame, AP_HOME)
            LOG.info("大厅识别成功，体力 %d/%d。", ap, limit)
            return 0
        if args.record:
            from tools.recorder import Recorder
            ui.recorder = Recorder(args.log_dir / f"{stamp}-trace")
        ui.startup()
        for key, label, action in steps:
            LOG.info("开始 %s (%s)", label, key)
            action(ui, args)
            LOG.info("完成 %s (%s)", label, key)
        LOG.info("运行结束。")
        return 0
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

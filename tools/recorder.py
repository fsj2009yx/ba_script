"""运行指定任务，记录该脚本的输入和前后页面。不会监听其他窗口。"""

import argparse
import json
import sys
import time
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.logger import save_frame


class Recorder:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=False)
        self.pending = None
        self.index = 0

    def observe(self, frame, anchor, action=None):
        if self.pending:
            elapsed = round(time.monotonic() - self.started, 3)
            after = f"{self.index:03d}-after-{anchor}.png"
            save_frame(frame, self.directory / after)
            self.pending.update(next_anchor=anchor, after=after, elapsed_s=elapsed)
            with (self.directory / "actions.jsonl").open("a", encoding="utf8") as stream:
                print(json.dumps(self.pending, ensure_ascii=False), file=stream)
            self.pending = None
        if action:
            self.index += 1
            before = f"{self.index:03d}-before-{anchor}.png"
            save_frame(frame, self.directory / before)
            self.pending = {"source": anchor, "action": action, "before": before}
            self.started = time.monotonic()


if __name__ == "__main__":
    from ba_daily import main
    from tasks.base import STEPS

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True, choices=[key for key, _, _ in STEPS])
    args, options = parser.parse_known_args()
    raise SystemExit(main(["--record", "--only", args.task, *options]))

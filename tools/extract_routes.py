"""从已完成的任务片段提取候选路径。候选数据仅供核对，不自动进入运行配置。"""

import argparse
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
TASK = re.compile(r"(开始|完成) .+ \((\w+)\)$")
ACTION = re.compile(
    r"(\w+) → (?:点击 \((\d+), (\d+)\)|滚轮 \((\d+), (\d+)\)，([+-]\d+) 格|(Enter|Esc|F|Left|Right))$"
)
RECORD = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}) (\w+) (.+)")


def completed_runs(lines):
    task = None
    for line in lines:
        match = RECORD.match(line)
        if not match:
            continue
        raw, level, text = match.groups()
        if level == "ERROR":
            task = None
        boundary = TASK.fullmatch(text)
        if boundary:
            verb, key = boundary.groups()
            if verb == "开始":
                task, actions = key, []
            elif key == task:
                yield task, actions
                task = None
            continue
        action = ACTION.fullmatch(text)
        if not task or not action:
            continue
        state, x, y, sx, sy, ticks, key = action.groups()
        if key:
            op = ("key", key)
        elif ticks:
            op = ("scroll", int(sx), int(sy), int(ticks))
        else:
            op = ("click", int(x), int(y))
        if actions and actions[-1][1:] == (state, op):
            continue
        actions.append((datetime.strptime(raw, "%Y-%m-%d %H:%M:%S,%f"), state, op))


def extract(directory):
    samples = defaultdict(list)
    for path in sorted(directory.glob("*.log")):
        for task, steps in completed_runs(path.read_text(encoding="utf8", errors="replace").splitlines()):
            for index, (stamp, state, op) in enumerate(steps):
                dest, elapsed = None, None
                if index + 1 < len(steps):
                    after, dest, _ = steps[index + 1]
                    elapsed = (after - stamp).total_seconds()
                samples[task, state, op, dest].append(elapsed)
    result = defaultdict(list)
    for (task, state, op, dest), times in samples.items():
        timings = [t for t in times if t is not None and 0 < t <= 30]
        result[task].append(
            {
                "source": state,
                "action": op,
                "next_anchor": dest,
                "samples": len(times),
                "median_s": round(median(timings), 3) if timings else None,
            }
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--logs", type=Path, default=ROOT / "logs")
    args = parser.parse_args()
    candidates = extract(args.logs)
    output = args.logs / "route-candidates.json"
    output.write_text(json.dumps(candidates, ensure_ascii=False, indent=2), encoding="utf8")
    print(output, sum(map(len, candidates.values())))

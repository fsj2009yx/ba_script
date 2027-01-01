# 仓库协作指南

本文件适用于整个仓库。默认用简体中文沟通。先用代码、测试或日志核实用户建议和自己的假设。发现反例时，说明证据、影响和可行的替代方案。

## 定位改动

- 命令行入口在 `ba_daily.py`，配置校验在 `core/config.py`。保留命令行参数优先于 `config.toml` 的规则。修改参数或默认值时，同步检查 `--help`、[使用说明](README.md)和[配置指南](docs/nextplan.md)。
- 任务顺序由 `tasks/base.py` 的 `STEPS` 定义，`--only` 只筛选任务。调度、冷却期间的任务穿插和失败重试由 `tasks/runner.py` 统一处理。
- 体力分配策略在 `strategies/`，扫荡和结算在 `services/`。修改预算时区分活动次数上限与全局预留体力。活动失败时，保留体力并跳过据点防御。

## 保护游戏状态

- 默认离线验证。仅在用户要求实机操作时运行会发送键鼠输入的命令，包括正式任务、`tools/recorder.py` 和 `tests.live_navigation`。`--dry-run` 也需要真实前台窗口，只验证大厅和体力识别。
- 任务通过 `core/navigator.py` 的 `UI` 操作页面，保留前台、窗口位置和遮挡检查。坐标以 1280×720 为基准。更新 `routes/*.json` 前，对照操作前后的截图核实页面和目标，翻页后重新定位。
- 扫荡确认前用 `SweepJournal.prepare()` 写入 `pending`，读取结算后余额再调用 `settle()`。存在未核实的提交时停止重试，保留 `*-active.json`，按[进度恢复说明](docs/nextplan.md#扫荡进度恢复)核对。

## 离线验证与提交

在 Windows x64、Python 3.12 的仓库根目录使用 PowerShell。首次安装或依赖变化后运行 `uv sync --locked --python 3.12`。修改代码后执行以下检查。

```powershell
.\.venv\Scripts\python.exe .\ba_daily.py --help
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -p "test_*.py" -v
```

- 新增离线用例放在 `tests/test_*.py`。涉及资源消耗时，覆盖识别失败和提交后未能确认结果的情形，断言不会重复发送确认操作。
- 修改直接依赖时同步更新 `pyproject.toml` 和 `requirements.txt`，运行 `uv lock`。安装镜像不可用时参考[贡献指南](.github/CONTRIBUTING.md)。
- 提交前检查 `git status` 和 `git diff --cached`，只提交本次改动。排除个人配置、日志、录制和扫荡进度。识别样本只保留脱敏后的必要区域。交付时说明实际运行的检查及尚未验证的行为。

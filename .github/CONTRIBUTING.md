# 参与开发

[使用说明](../README.md) · [配置和进度恢复](../docs/nextplan.md) · [CI 工作流](workflows/ci.yml)

## 运行离线检查

在 Windows x64 的项目根目录打开 PowerShell。测试会导入 Win32 模块并加载 OCR 模型，无需安装或启动游戏。

```powershell
uv sync --locked --python 3.12
.\.venv\Scripts\python.exe .\ba_daily.py --help
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -p "test_*.py" -v
```

`--help` 检查本地 `config.toml`。若文件不存在，脚本会先从 [config.toml.example](../config.toml.example) 生成它。修改公共默认值时请提交模板，个人配置留在本地。单元测试使用固定参数、临时配置、模拟窗口和 [图像样本](../tests/fixtures/)，与个人配置分开。请把新增的离线用例放到 `tests/test_*.py`，需要真实窗口的工具单独命名并显式运行。

推送到 `main`、新建或更新 PR 时，GitHub Actions 会执行上述配置检查和离线测试。也可以在 Actions → CI 中手动触发。同一 PR 有新提交时会取消旧任务。

依赖声明在 [pyproject.toml](../pyproject.toml)，完整版本和哈希在 [uv.lock](../uv.lock)。CI 使用 `uv export --locked` 将锁定结果导出到临时目录，再从 PyPI 按哈希安装，避免依赖锁文件中的镜像地址。修改直接依赖时，请同步更新 [requirements.txt](../requirements.txt) 并运行 `uv lock`。

### 改用 PyPI 安装

如果在下载依赖时访问清华镜像超时，可以在项目根目录执行以下命令。已有项目虚拟环境时跳过创建步骤。导出的文件只放在 `.venv` 中，不会覆盖仓库的 `requirements.txt`。

```powershell
if (-not (Test-Path .\.venv\Scripts\python.exe)) { uv venv --python 3.12 }
uv export --locked --quiet --output-file .\.venv\requirements.txt
uv pip sync --python .\.venv\Scripts\python.exe --default-index https://pypi.org/simple --require-hashes --no-build .\.venv\requirements.txt
uv pip check --python .\.venv\Scripts\python.exe
```

安装成功后回到[快速开始](../README.md#快速开始)，从 `--help` 继续。

## 从哪里开始改

| 代码 | 负责内容 |
| --- | --- |
| [ba_daily.py](../ba_daily.py)、[core/](../core/) | 命令行、配置校验、窗口与输入、截图、OCR、导航和异常恢复。 |
| [tasks/base.py](../tasks/base.py)、[tasks/runner.py](../tasks/runner.py) | 模块顺序、对抗赛冷却期的任务分组、重试和失败处理。 |
| [services/](../services/)、[strategies/](../strategies/) | 扫荡提交、奖励核对、进度记录和体力预算。 |
| [routes/](../routes/)、[assets/](../assets/) | 已核对的页面路径和局部识别模板。 |

修改任务时，除了成功路径，请覆盖识别失败和提交结果不明的情况。以下行为已有离线用例。

- [活动和体力](../tests/test_stamina.py)会在首次提交前核对加权目标。部分关卡缺星、单价缺失或存在未结算的提交时，不应继续扣减体力。
- [对抗赛](../tests/test_arena.py)核对扣票后才穿插任务，返回时重新检查票数和冷却时间。
- [每日奖励](../tests/test_missions.py)在 8/8 时先确认青辉石余额稳定，领取后连续两次读到“完成”且余额增加 20 才计为到账。核验超时后本轮不重复点击。
- [导航](../tests/test_routes.py)在翻页后重新定位目标。固定坐标可能随列表偏移，进入详情页后仍需核对关号。

## 维护页面路径

### 离线分析

先准备本地运行日志或脚本生成的 1280×720 截图。以下命令只处理本地文件。

```powershell
# 汇总已完成任务的操作，写入 logs/route-candidates.json
.\.venv\Scripts\python.exe .\tools\extract_routes.py

# 将文件名替换为实际截图名
.\.venv\Scripts\python.exe .\tools\inspect_screen.py .\logs\文件名.png
```

候选路径中的下一个操作可能发生在页面跳转之后。对照操作前后的截图确认来源、坐标和目标，再更新 `routes/*.json`。候选文件不会自动生效。

### 实机操作

> [!WARNING]
> 以下命令会向真实游戏窗口发送输入，均不在 CI 中运行。请按需单独执行，录制正常任务时可能消耗游戏资源。

```powershell
# 操作咖啡厅并记录前后画面
.\.venv\Scripts\python.exe .\tools\recorder.py --task cafe

# 实机导航检查。注入一次超时，模拟活动导航 OCR 失败，禁止提交扫荡
.\.venv\Scripts\python.exe -m tests.live_navigation
```

正式运行时也可追加 `--record`。录制器会将脚本发出的操作、输入前和下一次识别到页面时的截图保存在 `logs/*-trace/` 和其中的 `actions.jsonl`。实机导航检查使用 `logs/navigation-test/`。

提交 PR 时请说明改动影响的任务和已执行的测试。新增识别样本请只保留必要的局部画面，移除账号信息。提交前检查 `git status` 和 `git diff --cached`，避免带上个人配置、完整截图、日志或未完成的扫荡进度。

# 蔚蓝档案日常脚本

[![离线测试](https://github.com/fsj2009yx/ba_script/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/fsj2009yx/ba_script/actions/workflows/ci.yml)

面向《蔚蓝档案》简体中文 Windows 客户端的非官方日常自动化脚本。通过截图、模板匹配和 OCR 识别前台游戏画面，模拟键鼠完成日常任务。可以只跑选定模块，也可以让脚本在战术对抗赛冷却期间穿插其他任务。

> [!WARNING]
> 正式运行会操作游戏，可能消耗体力、票券等资源。游戏更新、窗口遮挡或识别错误都可能导致误操作。使用前请确认游戏运营方的相关规则，自行评估账号风险。首次使用建议先做只读检查，再选一个模块观察执行过程。

## 快速开始

需要 Windows x64、Python 3.12 x64 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。游戏内容区须为 16∶9，宽度至少 960 像素，建议全屏。脚本按 1280×720 的基准画面缩放坐标。

### 1. 安装并检查配置

在 PowerShell 中执行以下命令。若已下载 ZIP，解压后在包含 `ba_daily.py` 的目录打开 PowerShell，跳过前两行。

```powershell
git clone https://github.com/fsj2009yx/ba_script.git
Set-Location ba_script
uv sync --locked --python 3.12
.\.venv\Scripts\python.exe .\ba_daily.py --help
```

`--help` 无需启动游戏。首次运行时，脚本会在项目根目录从 [config.toml.example](config.toml.example) 生成 `config.toml`，然后列出当前参数、默认值和策略编号。**个人设置请改 `config.toml`**。

若安装时访问清华镜像超时，可[改用 PyPI 安装锁定版本](.github/CONTRIBUTING.md#改用-pypi-安装)。

### 2. 只读检查大厅

登录游戏并进入大厅，关闭弹窗。执行下面这行命令后，在 5 秒内切回游戏并保持前台。

```powershell
Start-Sleep -Seconds 5; .\.venv\Scripts\python.exe .\ba_daily.py --dry-run
```

看到“大厅识别成功”和正确的体力数值后再继续。`--dry-run` 不发送输入，只检查大厅和体力识别，无法验证后续每个页面。

如果你的游戏窗口标题不同，在 `config.toml` 的 `[defaults]` 下把 `window_names` 改成自己的完整标题，例如 `window_names = ["我的游戏窗口"]`。只想临时指定窗口时，追加 `--window "唯一标题片段"` 即可。匹配规则见[游戏窗口配置](docs/nextplan.md#游戏窗口)。

### 3. 运行任务

以下命令会实际操作游戏，按需选择一条。运行期间保持游戏在前台，避免同时手动操作。失焦后脚本暂停输入，默认等待 60 秒。需要中断时切回终端按 `Ctrl+C`。

```powershell
# 只签到和收邮件
.\.venv\Scripts\python.exe .\ba_daily.py --only signin mail

# 完整日常，启动时交互选择体力策略
.\.venv\Scripts\python.exe .\ba_daily.py

# 完整日常，预选策略 2，保留 40 点体力
.\.venv\Scripts\python.exe .\ba_daily.py --ap-strategy 2 --reserve-ap 40
```

## 任务和体力分配

`--only` 接受一个或多个模块名。脚本按下表顺序调度，与命令行中的排列顺序无关。

| 模块 | 执行内容 |
| --- | --- |
| `arena` | 战术对抗赛。每场结算后核对扣票，在冷却期间穿插已选的其他任务。只选此项时在场内等待。 |
| `signin`、`mail`、`cafe` | 签到、收邮件、处理咖啡厅。 |
| `schedule`、`bounty` | 按地点优先级安排日程，在选定悬赏区域扫荡最高三星关。 |
| `event`、`defense` | 按策略扫荡活动关卡，再用剩余可用体力扫荡据点防御的最高三星关。 |
| `daily` | 最后领取工作任务奖励。新领的体力留到下次运行。 |

**只想刷活动时请用 `--only event`。** `--event-cap` 只限制活动次数。若同时启用据点防御，即使设成 0，据点防御仍可使用预留量以外的体力。`--reserve-ap` 对两项都生效，默认为 0。

| 随仓库提供的编号 | 活动策略 |
| --- | --- |
| 1 | 自动找倒数三关，每关最多扫荡 4 次，跳过未达三星的关卡。 |
| 2 | 第 10、11、12 关按 1∶1∶2 分配。 |
| 3 | 第 9、10、11、12 关按 1∶1∶2∶2 分配。 |
| 4 | 只刷第 11 关。 |

```powershell
# 本轮只刷第 12 关，最多 8 次，不执行据点防御
.\.venv\Scripts\python.exe .\ba_daily.py --only event --ap-strategy 4 --event-stage 12 --event-cap 8

# 日程只去第 4、2 处，悬赏选第 3 区（讲堂）
.\.venv\Scripts\python.exe .\ba_daily.py --only schedule bounty --schedule-locations 4 2 --bounty-area 3
```

命令行参数优先于文件。修改配置后重启生效，策略编号随文件中的顺序变化。自定义权重、悬赏区域和日程地点编号见[配置指南](docs/nextplan.md)。

## 失败与续跑

- 脚本将运行日志、失败截图和扫荡进度写入 `logs/`，可用 `--log-dir` 指定目录。不同账号请使用不同目录，脚本不会自动区分账号。
- 可恢复的任务异常默认最多重试两次。活动失败会保留体力并跳过据点防御。页面无法确认、输入位置被遮挡或失焦超时时，请先检查日志和最后一张截图。
- 扫荡确认前会写入 `<任务>-active.json`。同一账号、活动和参数下，保留原目录即可续跑。全部结算后进度会自动归档。**清理日志时请保留未完成的进度文件。**
- 如果 `pending` 有值，上次扫荡结果尚未核实。请先对照游戏余额和结算日志，按[进度恢复说明](docs/nextplan.md#扫荡进度恢复)处理。结果不确定时保留原文件，避免重复消耗。

退出码 `0` 表示正常结束，`1` 表示任务失败或中止，`2` 表示参数、配置或运行锁创建出错。

## 测试与反馈

[GitHub Actions](.github/workflows/ci.yml) 在 Windows 上检查配置并运行离线测试，无需登录游戏。本地测试命令、实机操作注意事项和路径维护方法见[贡献指南](.github/CONTRIBUTING.md)。

[报告问题](https://github.com/fsj2009yx/ba_script/issues/new/choose)时请附运行命令、环境和出错前后的几行日志。公开截图前请遮盖昵称、UID、好友信息和个人路径，避免上传整个日志或录制目录。

## 许可证

项目代码采用 [GNU GPL v3](LICENSE)。本项目与游戏开发商、发行商无隶属关系。游戏名称、界面和美术素材的权利归各自权利人所有。

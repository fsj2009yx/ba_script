# 蔚蓝档案日常

简体中文 Windows 客户端，Python 3.12 x64。使用至少 960 像素宽的 16∶9 游戏内容区，建议全屏。脚本以 1280×720 为基准缩放坐标。运行期间保持游戏在前台，勿同时手动操作。

```powershell
cd E:\code_project\ba_script
# 已有项目虚拟环境时直接运行。首次安装可用 uv sync --locked 创建环境。
.\.venv\Scripts\python.exe .\ba_daily.py
```

## 配置体力策略

脚本在启动时读取项目根目录的 `config.toml`。输入菜单编号，或用 `--ap-strategy` 预选。默认提供两项。

| 选项 | 执行方式 |
| --- | --- |
| 1 | 活动倒数三关各最多扫荡 4 次。其余体力用于据点防御最高三星关。 |
| 2 | 先核对 10、11、12 关详情的三星和单价，按 1∶1∶2 分配扫荡次数。逐关按剩余预算取整，余数相同优先高关。只把剩余体力用于据点防御。 |

要增加第 3 项，把以下整段追加到文件末尾，保存并重新启动。用 `.\.venv\Scripts\python.exe .\ba_daily.py --help` 可以离线核对编号、名称和参数。

```toml
[[strategies]]
name = "优先刷第 11 关"
kind = "weighted"
stages = [10, 11, 12]  # 预期的倒数三关，按关号升序
weights = [1, 2, 1]    # 分别对应 10、11、12 关
```

例如各关单价均为 20、可用体力 240、次数不限时，这项策略会依次扫荡 12 关 3 次、11 关 6 次、10 关 3 次。

- 每项都需要非空的 `name` 和 `kind`。固定次数用 `kind = "fixed"` 和 `per_stage = 4`，按实际倒数三关执行，跳过未达三星的关卡。加权分配用 `kind = "weighted"` 和等长的 `stages`、`weights`，填写三个连续关号。次数、关号、权重均为 1 至 99 的整数。
- 编号按文件顺序从 1 生成，无需填写。末尾追加不会改变已有编号。插入、删除或重排后，请核对定时脚本中的 `--ap-strategy`。配置错误会在操作窗口前报告，整份配置停止加载。
- 旧格式 `[strategy.fixed]`、`[strategy.weighted]` 仍可使用。迁移时将它们分别改成 `[[strategies]]`，补上 `name` 和对应的 `kind`，保留原有参数。两种格式不能混用。
- `[defaults]` 可设置 `reserve_ap`、`event_cap`、`event_stage`、`bounty_area` 和 `arena_row`。命令行值优先，文件缺项使用程序默认值。`event_cap` 省略表示不限，设为 0 跳过活动。`event_stage` 为 0 时按策略选关，正数时只扫指定关，固定策略仍受每关上限约束。活动和据点防御共用 `reserve_ap`。
- `[recovery]` 控制重试次数、超时和失败后是否继续。`--dry-run`、活动上限为 0 或未选活动时不会询问策略。

## 日常执行顺序

默认先打战术对抗赛。通常 5 张票的 4 段冷却依次用来做签到和邮件、咖啡厅、日程、悬赏通缉。悬赏通缉和对抗赛直接在业务区切换。每场结算后先核对扣票，穿插的任务做完再回场核对票数和冷却。冷却太短或没有可穿插的任务时，留在场内等到可挑战。仅运行 `--only arena` 不会启动其他任务。日志末尾会汇总核对场数、穿插次数和场内等待秒数。

工作任务最后领取，领取后新增的体力留到下次运行。每日进度达到 8/8 时，脚本先确认领取前的青辉石余额稳定。领取后，只有连续两次读到按钮已完成且余额恰好增加 20，才记录到账。核验超时会保存截图并报告异常，本轮不重复点击。进入时已完成的奖励不计入本次增量。按 Ctrl+C 可中断。失焦时暂停，重新聚焦后重新识别画面。

## 常用命令

```powershell
# 只读检查，需事先把游戏大厅置于前台
.\.venv\Scripts\python.exe .\ba_daily.py --dry-run

# 正常执行，选择策略 2，保留 40 点体力
.\.venv\Scripts\python.exe .\ba_daily.py --ap-strategy 2 --reserve-ap 40

# 模块按预定顺序执行。活动总上限为 8 次
.\.venv\Scripts\python.exe .\ba_daily.py --only event defense daily --ap-strategy 2 --event-cap 8

# 仅核对测试结果，不操作游戏
.\.venv\Scripts\python.exe -m unittest discover -v
```

`--only` 可选 signin、mail、cafe、schedule、bounty、arena、event、defense、daily。仅指定 defense 时会按预留设置使用剩余体力。另有 `--event-stage`、`--bounty-area`、`--arena-row`、`--window`、`--log-dir`，详见 `--help`。

## 识别与恢复

- `core/` 管理窗口、输入、截图、识别、导航和恢复。`tasks/` 下每个业务独立执行，基本顺序见 `tasks/base.py`，冷却期间的分组和调度见 `tasks/runner.py`。公共扫荡与奖励处理在 `services/`，预算计算在 `strategies/`。
- `routes/` 按页面保存已核对的坐标操作。每一步验证来源和目标。固定位置也会受列表偏移影响，关卡详情仍要检查编号。活动入口、活动关卡号、空邮箱及零票有独立图像兜底。F、Enter、Esc 和左方向键在适用界面优先使用。
- 任务出错时，脚本先截图，再从可确认的页面返回大厅。可恢复的异常默认最多重试两次。活动失败会保留体力，跳过据点防御并继续工作任务。无法识别页面、输入位置被遮挡或失焦超时时停止。退出码 0 表示正常结束，1 表示任务失败或中止，2 表示运行锁创建失败、配置或命令行参数有误。
- 体力、次数或确认框无法核对时不提交扫荡。每次确认前原子写入 `logs/<任务>-active.json`，核对结算和余额后更新已完成次数。整个任务完成后归档成带时间戳的 JSON。同一日志目录、同一账号和相同参数下，未完成的计划可接着执行。
- 活动进度按算法、实际关卡、有效权重或每关上限、单价、总次数上限与预留体力比对。改名、重排后选中等价策略仍可续跑。参数冲突时保留进度并停止提交。旧进度中的编号按原有含义识别。
- 若 `pending` 有值，说明上次确认结果未知。请先对照游戏余额和最后一条结算日志。确实未扣款时可将该条 `pending` 改为 `null`。已经扣款时，把对应关卡的 `amount` 加到 `completed` 后再将 `pending` 置为 `null`。不确定时保留文件。换账号或切换活动前应先处理尚未结束的计划。
- 日志、完整截图和录制文件仅保存在本机，默认由 Git 忽略。未完成的进度也保存在日志目录，清理日志时请保留 `*-active.json`。

## 维护路径

```powershell
# 只解析历史日志，生成 logs/route-candidates.json
.\.venv\Scripts\python.exe tools/extract_routes.py

# 真实执行指定任务并录制，可能消耗对应资源
.\.venv\Scripts\python.exe tools/recorder.py --task cafe

# 读取一张本地截图，列出锚点
.\.venv\Scripts\python.exe tools/inspect_screen.py .\logs\文件名.png

# 实机注入一次页面超时，并模拟活动导航 OCR 失败，屏蔽扫荡提交
.\.venv\Scripts\python.exe -m tests.live_navigation
```

也可给正常命令追加 `--record`。录制器只记录脚本发出的操作，在 `logs/*-trace/` 中保存输入前和下一次已识别页面的截图及 `actions.jsonl`。历史日志的下一操作锚点未必是目标页面。核实路径后再更新 `routes/*.json`，候选记录不会自动生效。

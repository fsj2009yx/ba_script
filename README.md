# 蔚蓝档案日常

简体中文 Windows 客户端，Python 3.12 x64。使用至少 960 像素宽的 16∶9 游戏内容区，建议全屏。脚本以 1280×720 为基准缩放坐标。运行期间保持游戏在前台，勿同时手动操作。

```powershell
cd E:\code_project\ba_script
uv sync --locked
uv run .\ba_daily.py
```

输入 `1` 或 `2` 选择体力策略。可在 `config.toml` 修改扫荡次数、权重和重试上限。

| 选项 | 执行方式 |
| --- | --- |
| 1 | 活动倒数三关各最多扫荡 4 次。其余体力用于据点防御最高三星关。 |
| 2 | 先核对 10、11、12 关详情的三星和单价，按 1∶1∶2 分配。按整数次数取整，余数相同优先高关。只把剩余体力用于据点防御。 |

默认先打战术对抗赛。通常 5 张票的 4 段冷却依次用来做签到和邮件、咖啡厅、日程、悬赏通缉。悬赏通缉和对抗赛直接在业务区切换。每场结算后先核对扣票，穿插的任务做完再回场核对票数和冷却。冷却太短或没有可穿插的任务时，留在场内等到可挑战。仅运行 `--only arena` 不会启动其他任务。日志末尾会汇总核对场数、穿插次数和场内等待秒数。

工作任务最后领取，领取后新增的体力留到下次运行。每日进度达到 8/8 时，脚本先确认领取前的青辉石余额稳定。领取后，只有连续两次读到按钮已完成且余额恰好增加 20，才记录到账。核验超时会保存截图并报告异常，本轮不重复点击。进入时已完成的奖励不计入本次增量。按 Ctrl+C 可中断。失焦时暂停，重新聚焦后重新识别画面。

## 常用命令

```powershell
# 只读检查，需事先把游戏大厅置于前台
uv run .\ba_daily.py --dry-run

# 正常执行，选择策略 2，保留 40 点体力
uv run .\ba_daily.py --ap-strategy 2 --reserve-ap 40

# 模块按预定顺序执行。活动总上限为 8 次
uv run .\ba_daily.py --only event defense daily --ap-strategy 2 --event-cap 8

# 仅核对测试结果，不操作游戏
uv run python -m unittest discover -v
```

`--only` 可选 signin、mail、cafe、schedule、bounty、arena、event、defense、daily。仅指定 defense 时会按预留设置使用剩余体力。另有 `--event-stage`、`--bounty-area`、`--arena-row`、`--window`、`--log-dir`，详见 `--help`。

## 识别与恢复

- `core/` 管理窗口、输入、截图、识别、导航和恢复。`tasks/` 下每个业务独立执行，基本顺序见 `tasks/base.py`，冷却期间的分组和调度见 `tasks/runner.py`。公共扫荡与奖励处理在 `services/`，预算计算在 `strategies/`。
- `routes/` 按页面保存已核对的坐标操作。每一步验证来源和目标。固定位置也会受列表偏移影响，关卡详情仍要检查编号。活动入口、活动关卡号、空邮箱及零票有独立图像兜底。F、Enter、Esc 和左方向键在适用界面优先使用。
- 任务出错时，脚本先截图，再从可确认的页面返回大厅。可恢复的异常默认最多重试两次。活动失败会保留体力，跳过据点防御并继续工作任务。无法识别页面、输入位置被遮挡或失焦超时时停止。退出码 0 表示正常结束，1 表示任务失败或中止，2 表示运行锁创建失败或命令行参数有误。
- 体力、次数或确认框无法核对时不提交扫荡。每次确认前原子写入 `logs/<任务>-active.json`，核对结算和余额后更新已完成次数。整个任务完成后归档成带时间戳的 JSON。同一日志目录、同一账号和相同参数下，未完成的计划可接着执行。
- 若 `pending` 有值，说明上次确认结果未知。请先对照游戏余额和最后一条结算日志。确实未扣款时可将该条 `pending` 改为 `null`。已经扣款时，把对应关卡的 `amount` 加到 `completed` 后再将 `pending` 置为 `null`。不确定时保留文件。换账号或切换活动前应先处理尚未结束的计划。
- 日志、完整截图和录制文件仅保存在本机，默认由 Git 忽略。未完成的进度也保存在日志目录，清理日志时请保留 `*-active.json`。

## 维护路径

```powershell
# 只解析历史日志，生成 logs/route-candidates.json
uv run tools/extract_routes.py

# 真实执行指定任务并录制，可能消耗对应资源
uv run tools/recorder.py --task cafe

# 读取一张本地截图，列出锚点
uv run tools/inspect_screen.py .\logs\文件名.png

# 实机注入一次页面超时，并模拟活动导航 OCR 失败，屏蔽扫荡提交
uv run python -m tests.live_navigation
```

也可给正常命令追加 `--record`。录制器只记录脚本发出的操作，在 `logs/*-trace/` 中保存输入前和下一次已识别页面的截图及 `actions.jsonl`。历史日志的下一操作锚点未必是目标页面。核实路径后再更新 `routes/*.json`，候选记录不会自动生效。

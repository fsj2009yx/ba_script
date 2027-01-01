"""离线测试使用固定参数，不受本机 config.toml 的修改影响。"""

from core.config import AppConfig, FixedStrategy, Recovery, WeightedStrategy

RECOVERY = Recovery(
    ocr_retries=2,
    coordinate_retries=1,
    task_retries=2,
    page_timeout=12,
    loading_timeout=30,
    max_same_screen_actions=3,
    focus_timeout=60,
    continue_on_failure=True,
)
FIXED = FixedStrategy("日常定量", 4)
WEIGHTED = WeightedStrategy("活动优先", ((10, 1), (11, 1), (12, 2)))
CONFIG = AppConfig(RECOVERY, (FIXED, WEIGHTED))

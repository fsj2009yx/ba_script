"""离线测试使用固定参数，不受本机 config.toml 的修改影响。"""

from core.config import Recovery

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

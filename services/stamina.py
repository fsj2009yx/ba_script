import re
import time

from core.common import Stop

AP_HEADER = (508, 8, 603, 38)
AP_HOME = (532, 22, 612, 49)


def wait_ap(ui, state, box=AP_HEADER, timeout=22):
    deadline = ui.client.active_time() + timeout
    last_error = ""
    while ui.client.active_time() < deadline:
        _, frame = ui.wait(state, timeout=5, settle=0)
        try:
            amount, limit = ui.ratio(frame, box)
        except Stop as error:
            last_error = error
            time.sleep(0.5)
        else:
            return frame, amount, limit
    raise Stop(f"行动点读数在界面稳定后仍无法识别。{last_error}")


def projected_cost(ui, frame, available):
    for box in ((991, 349, 1095, 378), (1009, 474, 1110, 502)):
        forecast = ui.read(frame, box, confidence=0.7)
        amounts = re.findall(r"\d+", forecast)
        if len(amounts) == 2:
            before, after = map(int, amounts)
            if before == available and 0 < before - after <= 100:
                return before - after
    raise Stop("无法从关卡详情核对单次行动点消耗。")

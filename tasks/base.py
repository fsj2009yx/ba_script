from .arena import arena
from .bounty import bounty
from .cafe import cafe
from .defense import defense
from .event import event
from .mail import mail
from .missions import daily
from .schedule import schedule
from .signin import signin

STEPS = (
    ("arena", "战术对抗赛", arena),
    ("signin", "签到", signin),
    ("mail", "邮件", mail),
    ("cafe", "咖啡厅", cafe),
    ("schedule", "日程", schedule),
    ("bounty", "悬赏通缉", bounty),
    ("event", "活动扫荡", event),
    ("defense", "据点防御", defense),
    ("daily", "工作任务全部领取", daily),
)

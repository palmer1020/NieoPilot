import time

from pilot.act import screen
from pilot.base.stop import check_stop, instance
from pilot.see.dialogs import dialog_kind

NAME = {"main": "大号", "alt": "小号", "alt3": "小小号"}


def bonus_open(a) -> bool:
    if not all((a[y:y + 15, x:x + 15] > 235).all() for x in (355, 830) for y in (225, 460)):
        return False
    if dialog_kind(a) is not None:
        return False
    return all((a[280:370, x - 40:x + 40].min(2) < 200).mean() > 0.3 for x in (400, 530, 663, 794))


def bonus_hold(a=None, where="") -> bool:
    if not bonus_open(screen.raw_grab() if a is None else a):
        return False
    who = NAME.get(instance(), instance())
    screen.say(f"{who}玩奖金，等你操作（{where or '-'}）")
    t = time.time()
    while bonus_open(screen.raw_grab()):
        check_stop("玩奖金")
        time.sleep(1.0)
    screen.held_s += time.time() - t
    screen.say(f"{who}玩奖金框没了，接着跑（{time.time() - t:.0f} 秒）")
    time.sleep(1.0)
    return True

"""刷新登录：重启游戏，选账号，选服务器，进图后打开屏蔽和静音。

两样东西每台电脑自己截，放在 pilot/local/（不提交）：
  accounts/<号>.png        选账号页上，这个号卡片顶部的米米号那一小块
  server_digit_<编号>.png  选服务器页上，服务器编号那个数字
缺卡片图就不点，这次登录算失败，不会登错号。缺 3 号服的数字图就选第一个位置。
"""
import datetime as dt
import os
import time
from typing import Optional

import numpy as np

from pilot.act import screen
from pilot.act.bag import check_bags
from pilot.act.dialogs import clear_dialogs
from pilot.act.screen import ck, click, grab, last_map, reader, save, say
from pilot.base.clock import last_six_am
from pilot.base.config import LOCAL_DIR, LOGS_DIR
from pilot.base.log_lines import connection_timed_out, line_has_login_swf
from pilot.base.pet_swf import PetSwf
from pilot.base.points import point
from pilot.base.stop import check_stop, instance
from pilot.see.dialogs import dlg
from pilot.see.probes import find, load_image

CARD_X = (215, 598, 996)
CARD_UID_ROWS = (0, 60, 1200, 200)
SERVER_KEYS = ("新系统.服务器一", "新系统.服务器二", "新系统.服务器三")
SERVER_DIGIT_XY = ((307, 241), (736, 241), (307, 300))      # 三个位置上编号数字的中心，编号会换位置
ACCOUNT_SERVER = {"alt3": 2}                                # 小小号在测试服，其他号在 3 号服
LOGIN_BLUE = (47, 167, 238)
LOGIN_BACK = (1146, 58)     # 账号密码页右上角「返回」
SWITCHES = {"新系统.屏蔽": (1159, 626), "新系统.静音": (1129, 628)}

SWF_WAIT_S = 60.0
LOGIN_WAIT_S = 25.0
SERVER_WAIT_S = 12.0        # 选服后台式机 1.8 秒进图，笔记本实测 4 秒左右；离开选服页就不再点
CLICK_GAP_S = 0.25


class ServerDown(Exception):
    """连不上游戏服务器。重启游戏没有用，只能过一阵再试。"""


def _check_server(net) -> None:
    if any(connection_timed_out(line) for line in net.lines()):
        raise ServerDown


def _server_digit() -> int:
    env = os.environ.get("NIEO_SERVER", "").strip()
    return int(env) if env.isdigit() else ACCOUNT_SERVER.get(instance(), 3)


def _local_image(name: str):
    path = os.path.join(LOCAL_DIR, name)
    if not os.path.isfile(path):
        say(f"缺 pilot/local/{name}，先截好这张图")
        return None
    return load_image(path)


def _alt_card_index(a) -> Optional[int]:
    """小号人物是深蓝圆头：哪张卡片上深蓝像素多。认不出返回 None。"""
    n = []
    for cx in CARD_X:
        b = a[240:340, cx - 70:cx + 70]
        n.append(int(((b[..., 0] < 45) & (b[..., 1] < 45) & (b[..., 2] > 90) & (b[..., 2] < 170)).sum()))
    return int(np.argmax(n)) if max(n) >= 600 and min(n) < 150 else None


def _find_card(uid_image):
    """在选账号页上找本号的卡片，返回点哪里。"""
    a = grab()
    if instance() == "alt":
        k = _alt_card_index(a)
        if k is not None:
            return CARD_X[k], 300
    if uid_image is None:
        return None
    score, (x, y) = find(a, uid_image, CARD_UID_ROWS)
    return (x, y + 170) if score >= 0.85 else None


def _pick_account(to: float = 8.0) -> bool:
    """双击本号的卡片。认不出就不点：点错会登成别的号，把正在玩的那个挤下线。"""
    uid_image = _local_image(f"accounts/{instance()}.png")
    if uid_image is None and instance() != "alt":
        save("login_card_fail")
        return False
    t = screen.Timer(to)
    while t.left() > 0:
        check_stop("选账号")
        xy = _find_card(uid_image)
        if xy:
            click(*xy, ui=True)
            time.sleep(0.08)
            click(*xy, ui=True)
            return True
        time.sleep(0.25)
    say(f"选账号页认不出 {instance()} 的卡片，截图 {save('login_card_fail')}")
    return False


def _server_page(a) -> bool:
    x, y = point("新系统.登录探针")
    p = a[y - 1:y + 2, x - 1:x + 2].reshape(-1, 3)
    return bool((np.abs(p - np.array(LOGIN_BLUE)).max(1) <= 15).mean() >= 0.8)


def _find_server(to: float = 4.0) -> Optional[str]:
    """写着本号服务器编号的是哪个位置。列表出来时有动画，所以多看几次。认不出 3 号服就用第一个位置，别的服不点。"""
    default = SERVER_KEYS[0] if _server_digit() == 3 else None
    digit = _local_image(f"server_digit_{_server_digit()}.png")
    if digit is None:
        save("login_server_fail")
        return default
    h, w = digit.shape[:2]
    t = screen.Timer(to)
    while t.left() > 0:
        check_stop("选服务器")
        time.sleep(0.3)
        a = grab()
        scores = [find(a, digit, (x - w // 2 - 4, y - h // 2 - 4, x + w - w // 2 + 4, y + h - h // 2 + 4))[0]
                  for x, y in SERVER_DIGIT_XY]
        first, second = sorted(scores, reverse=True)[:2]
        if first >= 0.8 or (first >= 0.65 and first - second >= 0.1):      # 低画质时数字会糊
            return SERVER_KEYS[scores.index(first)]
    say(f"认不出 {_server_digit()} 号服，分数 {[round(s, 2) for s in scores]}，截图 {save('login_server_fail')}")
    return default


def _to_server_page(log, net) -> Optional[str]:
    """轮流点「确认」和「登录」，直到服务器列表出来。返回 'server'、'map'（直接进了图）或 None。"""
    t, k, last = screen.Timer(LOGIN_WAIT_S), 0, 0.0
    while t.left() > 0:
        check_stop("登录")
        if log.poll_map() is not None:
            return "map"
        if _server_page(grab()):
            return "server"
        _check_server(net)
        if time.time() - last >= CLICK_GAP_S:
            ck(("新系统.普通确认", "新系统.登录")[k % 2])
            k, last = k + 1, time.time()
        time.sleep(0.05)
    say(f"{LOGIN_WAIT_S:.0f} 秒没到选服务器页，截图 {save('login_no_server_page')}")
    return None


def _enter_server(key: str, log, net) -> bool:
    """点服务器直到进图。先看日志再点：图已经出来还多点一下，人会走进传送舱的出口。"""
    t, last = screen.Timer(SERVER_WAIT_S), 0.0
    while t.left() > 0:
        check_stop("进服务器")
        if log.poll_map() is not None:
            return True
        _check_server(net)
        if time.time() - last >= CLICK_GAP_S and _server_page(grab()):
            ck(key)
            last = time.time()
        time.sleep(0.05)
    say(f"选服务器后 {SERVER_WAIT_S:.0f} 秒没进图")
    return False


def _start_and_pick() -> bool:
    """开始 → 选本号的卡片。没看到卡片可能是停在账号密码页：点右上角「返回」再走一遍，不输密码。"""
    for k in range(2):
        for _ in range(4):
            ck("新系统.开始")
            time.sleep(0.05)
        if _pick_account():
            return True
        if not os.path.isfile(os.path.join(LOCAL_DIR, f"accounts/{instance()}.png")):
            return False                    # 缺图才认不出，重走也一样
        if k == 0:
            say("点「返回」，重走一遍登录")
            click(*LOGIN_BACK, ui=True)
            time.sleep(1.0)
    return False


def _click_until_map() -> bool:
    log, net = reader(), reader()       # 一个看进图，一个看连不连得上
    if not _start_and_pick():
        return False
    where = _to_server_page(log, net)
    if where != "server":
        return where == "map"
    g = screen.game()
    g.window.measure(g.capture.client())        # 只在登录界面量画布，进图后不再量
    key = _find_server()
    return key is not None and _enter_server(key, log, net)


def _switch_on(a, xy) -> bool:
    r, g, _b = a[xy[1], xy[0]]
    return bool(r > 150 and g < 130)            # 开着是橙红（静音那个偏暗，实测 168,36,0），关着是黄


def _shield_after_map() -> None:
    """打开屏蔽和静音。它们是开关，先看颜色，关着才点。"""
    if screen.wait(dlg, 1.5) is not None:       # 夜里进图会弹框
        clear_dialogs(quiet=0.5)
    for key, xy in SWITCHES.items():
        for _ in range(3):
            if _switch_on(grab(), xy):
                break
            ck(key)
            time.sleep(0.6)
        else:
            say(f"{key} 没打开")


def login_only() -> bool:
    """游戏已经停在登录页：登录到屏蔽完成。连不上服务器时抛 ServerDown。"""
    if not _click_until_map():
        return False
    _shield_after_map()
    say(f"登录完成，在 {last_map()} 图")
    return True


def refresh_only() -> bool:
    """仅刷新：重启游戏，停在登录页。"""
    g = screen.game()
    if g.window.find_window():
        grab()
    log = reader()
    if not g.restart_game():
        return False
    t = screen.Timer(SWF_WAIT_S)
    while t.left() > 0:
        check_stop("等登录页")
        if log.wait(line_has_login_swf, 1.0):
            return True
    say(f"重启后 {SWF_WAIT_S:.0f} 秒没到登录页")
    return False


_swf_looked = False


def _look_pet_swf() -> None:
    """每次开程序抽查一遍普通 PetSWF。没换好只提醒：要关了游戏才能换，不在这里动游戏文件。"""
    global _swf_looked
    if _swf_looked:
        return
    _swf_looked = True
    try:
        bad = PetSwf().glance()
    except Exception as e:
        say(f"普通 PetSWF 没查成：{e}")
        return
    if bad:
        say(f"普通 PetSWF 没换好：{'；'.join(bad)}。关掉游戏后跑 python -m pilot.run.pet_swf apply")


def refresh_to_shield(max_retries: int = 3) -> bool:
    """刷新登录：重启游戏，登录，打开屏蔽和静音。失败就再来，最多 max_retries 次。

    连不上服务器时不重启重试，直接返回 False。
    """
    _look_pet_swf()
    for k in range(max_retries + 1):
        check_stop("刷新登录")
        try:
            if refresh_only() and login_only():
                mark_refreshed()
                return True
        except ServerDown:
            say("连不上游戏服务器，这次不再重启，过一阵再试")
            return False
        say(f"刷新登录第 {k + 1} 次没成功")
    return False


a_refresh = refresh_to_shield


def reconnect(lead: Optional[str] = "斯特尔", follow: Optional[str] = "鱼龙王", heal=(), bag2: bool = False, repair=None,
              check=None, tries: int = 1, after_follow=None) -> bool:
    """所有模式开局和刷新重连都走这里：刷新登录，再开一次背包核对、恢复、首发、跟随（bag.check_bags）。

    bag2=True：这个模式要用背包二，先核对它；repair 见 check_bags。
    check() 返回缺的东西就再刷新，最多 tries 次。after_follow() 是跟随之后要插进来做的事（元神、孵化到点）。
    lead、follow、heal 都不给就只刷新，不开背包。
    """
    for _ in range(tries):
        if not refresh_to_shield():
            continue
        missing = check() if check else None
        if not missing:
            break
        say(f"重连后检查不过：{missing}")
    else:
        return False
    if (lead or follow or heal) and not check_bags(heal=heal, lead=lead, follow=follow, bag2=bag2, repair=repair):
        return False
    if follow and after_follow:
        after_follow()
    return True


def mode_start(follow: str = "鱼龙王", **kw) -> bool:
    """每个模式的开头：刷新登录，核对背包，斯特尔首发，跟随。"""
    return reconnect(follow=follow, **kw)


def _mark_path() -> str:
    return os.path.join(LOGS_DIR, f"last_refresh_{instance()}.txt")


def mark_refreshed() -> None:
    os.makedirs(os.path.dirname(_mark_path()), exist_ok=True)
    with open(_mark_path(), "w", encoding="utf-8") as f:
        f.write(dt.datetime.now(dt.timezone.utc).isoformat())


def nier_restart_due(now: Optional[dt.datetime] = None) -> bool:
    """上次刷新在最近一个北京 06:00 之前，就该重启。没有记录时不强行重启。"""
    try:
        with open(_mark_path(), encoding="utf-8") as f:
            return dt.datetime.fromisoformat(f.read().strip()) < last_six_am(now)
    except (OSError, ValueError):
        return False


def kicked() -> bool:
    """被踢回了登录页：掉线、被顶号、维护，或者北京 06:00 换天。"""
    return screen.game().log.at_login


def back_online(**kw) -> bool:
    """被踢回登录页就重新登录，参数同 reconnect。没被踢什么也不做。返回现在能不能接着跑。

    各模式在两步之间、两场之间调一次；做到一半被踢的那一步要重做。
    """
    if not kicked():
        return True
    say(f"回到了登录页，重新登录。截图 {save('kicked')}")
    return reconnect(**kw)

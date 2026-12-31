"""大号每日日常：一块一块按 STEPS 的顺序跑。

命令行：python -m pilot.modes.dailies <从哪块> <到哪块> [--no-release]
哪块失败就截图、清框、跳到下一块，最后汇总；只有 refresh / follow 失败才整个停下。
"""
import json
import os
import sys
import time

from pilot.base.config import DATA_DIR
from pilot.base.stop import Stopped, check_stop, instance
from pilot.modes import shared as D

with open(os.path.join(DATA_DIR, "dailies.json"), encoding="utf-8") as _f:
    DATA = json.load(_f)

TWO_OK, ONE_OK, RESULT_OK = (517, 437), (600, 440), (592, 440)

# 本次运行的背包状态：ready = 已经为哪个活动备好（下次不用再开背包），opens = 开了几次
BAG = {"ready": None, "opens": 0}


def pt(map_id: int, name: str) -> tuple:
    """dailies.json 里的地图坐标。"""
    return tuple(DATA["地图"][str(map_id)][name])


def _until(f, to: float, dt: float = 0.05) -> bool:
    end = time.time() + to
    while time.time() < end:
        check_stop()
        if f():
            return True
        time.sleep(dt)
    return False


def find_tpl(a, name: str, region, score: float = 0.85):
    """在 region 里滑动找模板，返回 (中心x, 中心y, 分数)；没找到或没有模板图时返回 None。"""
    path = os.path.join(DATA_DIR, "templates", name)
    if not os.path.isfile(path):
        D.say(f"缺模板图 {name}，当作没找到")
        return None
    import cv2
    import numpy as np

    # cv2.imread 在 Windows 上打不开中文路径，所以先读字节再解码
    t = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    x0, y0, x1, y1 = region
    if t is None or t.shape[0] > y1 - y0 or t.shape[1] > x1 - x0:
        return None
    part = cv2.cvtColor(a[y0:y1, x0:x1].astype(np.uint8), cv2.COLOR_RGB2BGR)
    _, v, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(part, t, cv2.TM_CCOEFF_NORMED))
    if v < score:
        return None
    return x0 + x + t.shape[1] // 2, y0 + y + t.shape[0] // 2, round(float(v), 3)


# ---------- 背包准备 ----------

def prep(**kw) -> bool:
    """D.prep_pets 加上记账：背包状态变了，之前备好的就不算了。"""
    BAG["ready"] = None
    BAG["opens"] += 1
    ok = D.prep_pets(**kw)
    D.say(f"背包：本次运行第 {BAG['opens']} 次打开，{'好了' if ok else '没弄好'}")
    return bool(ok)


def prep_for(activity: str, close: bool = True) -> bool:
    """做某个活动之前恢复精灵、设首发。前一步已经顺手备好的，不再开背包。"""
    if BAG["ready"] == activity:
        BAG["ready"] = None
        D.say(f"{activity}：背包已经备好")
        return True
    if not prep(**DATA["准备"][activity], close=close):
        return False
    BAG["ready"] = DATA["做完也算备好"].get(activity)
    return True


# ---------- 登录 ----------

def a_refresh() -> bool:
    BAG["ready"] = None
    return bool(D.a_refresh())


def a_follow() -> bool:
    """开局一次：核对背包二和背包一，跟随，整个日常有效。大号同一次开背包顺便备好依卢；背包二不对就重新放。"""
    BAG["ready"] = None
    BAG["opens"] += 1
    if not D.check_bags(heal=DATA["准备"]["依卢"]["heal"], bag2=True, repair=D.reset_bag2):
        return False
    if instance() == "main":
        BAG["ready"] = "依卢"
    return True


def a_relogin(timers: bool = True) -> bool:
    """过了 06:00 或断线：重连 → 斯特尔首发、鱼龙王跟随 → 到点的计时任务 → 召唤超能NoNo。"""
    from pilot.modes.timers import run_if_due

    BAG["ready"] = None
    return bool(D.reconnect(lead="斯特尔", follow="鱼龙王", after_follow=run_if_due if timers else None)
                and a_summon_nono())


# ---------- 资源点 ----------

def once_daily(a) -> bool:
    """「每天只能挖掘1次」或「次数达到了最大值」框：今天已经采过。"""
    region = (400, 290, 820, 400)
    return any(find_tpl(a, name, region) for name in ("res_once_daily.png", "max_reached_text.png"))


def poke(x, y, seen, to: float, every: float = 0.3):
    """一直点同一个点，直到 seen(画面) 成立。返回那一帧，没等到是 None。"""
    end, clicked = time.time() + to, 0.0
    while time.time() < end:
        check_stop()
        a = D.grab()
        if seen(a):
            return a
        if time.time() - clicked >= every:
            D.click(x, y)
            clicked = time.time()
        time.sleep(0.1)
    return None


@D.guard_paused()
def resource(x, y, name: str, to: float = 15, spam: float = 0.3) -> bool:
    """采一个资源点：连点它直到出框 → 两按钮框左确认 → 结果框确认。今天采过也算完成。

    先弹单按钮说明框的（如 34 藤结晶）点掉继续等，出过框就不再点它。spam 是隔几秒点一下，0 = 只点一次。
    """
    D.click(x, y)
    end, clicked, boxes = time.time() + to, time.time(), 0
    while time.time() < end:
        check_stop(name)
        a = D.grab()
        if D.two_btn(a):
            break
        if D.dlg(a):
            boxes += 1
            D.save(f"res_pre_{name}", a)
            D.click(*ONE_OK)
            if once_daily(a):
                D.say(f"{name}：今天已经采过")
                D.handle_dialogs(two="cancel", quiet=1.0)
                return True
            time.sleep(0.8)
        elif spam and not boxes and time.time() - clicked >= spam:
            D.click(x, y)
            clicked = time.time()
        time.sleep(0.1)
    else:
        D.save(f"res_none_{name}")
        D.say(f"{name}：{to} 秒没出两按钮框（单按钮框 {boxes} 个）")
        return False
    D.click(*TWO_OK)
    a = D.wait(lambda a: D.dlg(a) and not D.two_btn(a), 12)
    if a is None:
        D.save(f"res_fail_{name}")
        D.say(f"{name}：左确认后没出结果")
        return False
    D.save(f"res_{name}", a)
    D.click(*RESULT_OK)
    D.wait(lambda a: not D.dlg(a), 3)
    # 多点的那几下会再叠几层「是否采集」框，挡住世界地图，全部取消
    D.handle_dialogs(two="cancel", quiet=1.0)
    D.say(f"{name}：OK")
    return True


def ore(map_id: int, name: str, **kw) -> bool:
    """采 dailies.json 里的一个矿。失败时清掉残留的框，让路线接着走。"""
    if resource(*pt(map_id, name), f"{map_id}{name}", **kw):
        return True
    D.handle_dialogs(two="cancel", quiet=0.5)
    return False


def go(map_id: int, target: int, to: float = 20) -> bool:
    """点 map_id 图上「去<target>」的出口。"""
    return bool(D.goto_click(*pt(map_id, f"去{target}"), target, to=to))


# ---------- 签到、训练营、NoNo ----------

def _bee_claim() -> None:
    """每月领一次小蜜蜂奖（到期由 monthly 判断）。点完那一行「未领取」变了才记成功，否则明天再试。"""
    from pilot.modes import monthly

    if not monthly.due("bee"):
        return
    c = DATA["签到"]
    before = D.grab()
    D.click(*c["小蜜蜂按钮"])
    D.clear_dialogs(quiet=1.0, first_to=4.0)
    after = D.grab()
    D.save("bee_after_click", after)
    if D.diff(after, before, tuple(c["小蜜蜂未领取那行"])) > 15:
        monthly.note_ok("bee")
        D.say("小蜜蜂：本月已领")
    else:
        monthly.note_fail("bee", "点了以后「未领取」那行没变")


@D.guard_paused()
def a_signin() -> bool:
    """每日签到：右上日历 → 我要签到 → 清框 → 小蜜蜂 → 关闭。"""
    c = DATA["签到"]
    b = D.grab()
    D.click(*c["日历"])
    if D.wait_box_change(b, tuple(c["面板区"]), 5) is None:
        D.save("signin_no_panel")
        D.say("签到面板没开")
        return False
    D.click(*c["我要签到"])
    D.say("签到，清对话框", D.clear_dialogs(quiet=2.0, first_to=3.0))
    _bee_claim()
    D.click(*c["关闭"])
    time.sleep(0.5)
    return True


def camp_taken(a, x: int) -> bool:
    """训练营第 x 列页签下面有橙色小字「进行/完成」= 已经接了。小字的 y 还没量，量好之前一律当没接（多点一次接受没有害处）。"""
    c = DATA["训练营"]
    if not c["进行完成小字y"]:
        return False
    y0, y1 = c["进行完成小字y"]
    p = a[y0:y1, x - 22:x + 22].astype(int)
    orange = (p[..., 0] > 200) & (p[..., 1] > 70) & (p[..., 1] < 170) & (p[..., 2] < 70)
    return int(orange.sum()) >= c["已领最少像素"]


@D.guard_paused()
def a_camp() -> bool:
    """精灵训练营：接第 4、5、6 个任务，接过的跳过。"""
    c = DATA["训练营"]
    b = D.grab()
    D.ck("新系统.每日任务")
    if D.wait_box_change(b, tuple(c["面板区"]), 10, settle=0.6) is None:
        D.save("camp_no_panel")
        D.say("训练营没开")
        return False
    for x in c["页签x"]:
        b = D.grab()
        if camp_taken(b, x):
            D.say("训练营", x, "已经接了")
            continue
        D.click(x, c["页签y"])
        D.wait_box_change(b, tuple(c["文字区"]), 2.0, thr=8)
        D.click(*c["接受"])
        D.say("训练营", x, "对话框", D.clear_dialogs(quiet=1.5, first_to=3.0))
    D.click(*c["关闭"])
    time.sleep(0.5)
    return True


def summon_white(a) -> bool:
    """超能NoNo 面板的白色「召唤」按钮出来了。2.1.1 的按钮上沿偏灰，实测 (211,237,236)。"""
    return all(a[y:y + 6, x:x + 6].min() >= 205 for x, y in DATA["超能NoNo"]["白探针"])


def _nono_renew() -> None:
    """超能NoNo 续费的入口还没学，到期只截图记一笔，不点。"""
    from pilot.modes import monthly

    if monthly.due("renew"):
        D.save("nono_renew_todo")
        monthly.note_fail("renew", "续费入口还没学")


def a_summon_nono() -> bool:
    """点超能NoNo 图标（重复点不会关）直到出白按钮 → 召唤到身边。"""
    c = DATA["超能NoNo"]
    end = time.time() + 8
    while time.time() < end:
        check_stop("召唤超能NoNo")
        D.click(*c["图标"])
        if D.wait(summon_white, 0.5) is not None:
            _nono_renew()
            D.click(*c["召唤"])
            time.sleep(1.5)
            D.say("召唤超能NoNo")
            return True
    D.save("summon_fail")
    D.say("超能NoNo 面板没出白按钮")
    return False


# ---------- 战斗里逃跑 ----------

def in_battle() -> bool:
    return bool(D.in_battle_panel(D.grab()))


def escape_battle() -> bool:
    """走路误点野生精灵进了战斗：逃跑。"""
    ok, _ = D.WF.escape_flow(D.grab, D.click, lambda: D.click(1100, 645), emit=D.say)
    return bool(ok)


# ---------- 帕诺星系 ----------

def a_kloss() -> bool:
    """克洛斯星：10 黄晶矿 → 11 布布植物。"""
    if not D.goto_planet("新地图.帕诺星系.克洛斯星", 10):
        return False
    D.map_ready()
    ok = ore(10, "黄晶矿", to=25)
    r = D.reader()
    if not (D.xxabb(pt(10, "B"), done=D.map_arrived(11, r), to=22, gap=0.12) or r.wait_map(11, 8)):
        D.save("kloss_no11")
        D.say("10 → 11 没进去")
        return False
    D.map_ready()
    end = time.time() + 15
    while time.time() < end and not D.dlg(D.grab()):
        check_stop("布布植物")
        D.click(*pt(11, "布布植物"))
        time.sleep(0.3)
    n = D.clear_dialogs(quiet=3.0, first_to=2.0)
    D.say("布布植物 对话框", n)
    if not n:
        D.save("bubu_none")
    return bool(ok and n)


def a_ocean() -> bool:
    """海洋星：20 甲烷 → 21 黄晶矿 → 22。"""
    if not D.goto_planet("新地图.帕诺星系.海洋星", 20):
        return False
    ok = ore(20, "甲烷")
    if not go(20, 21):
        return False
    ok = ore(21, "黄晶矿") and ok
    return go(21, 22) and ok


def hover_path(x0, y0, x1, y1, steps: int = 10, dt: float = 0.04) -> None:
    """后台鼠标一路移过去，工具才会跟着走；直接点放不上去。"""
    for i in range(steps + 1):
        t = i / steps
        D.hover(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
        time.sleep(dt)


def _open_toolbox() -> bool:
    b = D.grab()
    D.click(*pt(22, "罐身"))
    if D.wait_box_change(b, tuple(DATA["伊优"]["工具箱区"]), 12) is None:
        D.save("yy_no_toolbox")
        D.say("伊优工具箱没出")
        return False
    return True


def _stain_or_box(a) -> bool:
    return D.dlg(a) or not D.map_probe("污渍1", 22, a=a)


@D.guard_paused()
def a_yiyou() -> bool:
    """22 伊优的环保宣言：点罐身出工具箱 → 补丁放到罐顶 → 吸尘器吸两坨绿污 → 清奖励框。"""
    c = DATA["伊优"]
    if D.last_map() != 22 and not (D.goto_planet("新地图.帕诺星系.海洋星", 20) and go(20, 21) and go(21, 22)):
        D.say("去不了 22")
        return False
    if not _open_toolbox():
        return False
    # ui=True：工具箱盖在地图的禁点区上，点它不算点地图
    D.click(*c["补丁"], ui=True)
    time.sleep(0.5)
    b = D.grab()
    hover_path(*c["补丁起点"], *c["补丁放到"])
    time.sleep(0.3)
    D.click(*c["补丁放到"])
    if D.wait(lambda a: D.diff(a, b, tuple(c["罐顶区"])) > 15, 3) is None:
        D.save("yy_patch_fail")
        D.say("补丁没放上去")
        return False
    D.click(*c["吸尘器"], ui=True)
    time.sleep(0.5)
    hover_path(*c["吸尘器起点"], *c["第一坨"])
    time.sleep(0.3)
    for _ in range(60):
        check_stop("伊优吸尘")
        D.click(*c["第一坨"])
        time.sleep(0.08)
        if _stain_or_box(D.grab()):
            break
    if not D.dlg(D.grab()):
        hover_path(*c["第一坨"], *c["第二坨"])
        time.sleep(0.3)
        D.click(*c["第二坨"])        # 第二坨只点一次，多点会点到人物
    n = D.clear_dialogs(quiet=2.0, first_to=8.0)
    D.say("伊优 对话框", n)
    if not n:
        D.save("yy_no_dialog")
    return bool(n)


@D.guard_paused()
def _lift_stone() -> bool:
    """15 练功石：出游戏说明 → 确认 → 连点「鼓励」28 秒 → 出奖励框。"""
    c = DATA["练功石"]
    b = D.grab()
    D.click(*pt(15, "练功石"))
    if D.wait_box_change(b, tuple(c["说明区"]), 12) is None:
        D.save("lg_no_rules")
        D.say("练功石游戏说明没出")
        return False
    D.click(*c["确认"])
    end = time.time() + c["点几秒"]
    while time.time() < end:
        check_stop("练功石")
        D.click(*c["鼓励"])
        time.sleep(0.12)
    if D.wait(D.dlg, 15) is None:
        D.save("lg_no_reward")
        D.say("练功石结束没出奖励")
        return False
    D.say("练功石 对话框", D.clear_dialogs(quiet=2.0))
    return True


def a_volcano() -> bool:
    """火山星：15 黄晶矿 → 练功石小游戏 → 16 甲烷。"""
    if not D.goto_planet("新地图.帕诺星系.火山星", 15):
        return False
    ok = ore(15, "黄晶矿")
    ok = _lift_stone() and ok
    return go(15, 16) and ore(16, "甲烷") and ok


def a_twins() -> bool:
    """双子阿尔法 105 → 106，再到贝塔 46 → 49。"""
    if not D.goto_planet("新地图.帕诺星系.双子阿尔法星", 105):
        return False
    ok = ore(105, "蘑菇结晶")
    if not go(105, 106):
        return False
    ok = ore(106, "纳格晶体") and ok
    ok = ore(106, "豆豆果实") and ok
    if not go(106, 46):
        return False
    D.map_ready()
    r = D.reader()
    # 46 要踩开两条传送带（点 1、2）才过得去；路上有野生精灵，撞到就逃跑
    if not (D.xxabb(pt(46, "B"), a=pt(46, "A"), pre=[pt(46, "1"), pt(46, "2")], done=D.map_arrived(49, r),
                    to=60, battle=escape_battle) or r.wait_map(49, 5)):
        D.save("twins_no49")
        D.say("46 → 49 没进去")
        return False
    D.map_ready()
    return ore(49, "电能石", to=20) and ok


def a_helka() -> bool:
    """赫尔卡：30 → 33 神秘通道拖宝石 → 34 藤结晶。"""
    if not (D.goto_planet("新地图.帕诺星系.赫尔卡星", 30) and go(30, 33) and D.run_step(33, 34)):
        return False
    D.map_ready()
    return ore(34, "藤结晶", to=25)


def _drop_slab() -> bool:
    """25：点小石子直到石板倒下，坡才走得上去。"""
    def down():
        if D.map_probe("石板倒", 25):
            return True
        D.click(*pt(25, "小石子"))
        return False
    return _until(down, 20, 0.2)


def a_yunxiao() -> bool:
    """云霄星 25：打落石板 → 走上坡 → 甲烷。"""
    if not D.goto_planet("新地图.帕诺星系.云霄星", 25):
        return False
    if not _drop_slab():
        D.save("yx_slab")
        D.say("25：石板没倒")
        return False
    if not D.xxabb(pt(25, "坡顶"), a=pt(25, "中立A"), done=lambda: not D.map_probe("人在落地点", 25), to=20):
        D.save("yx_no_walk")
        D.say("25：人没走上坡")
        return False
    return ore(25, "甲烷", to=25)


@D.guard_paused()
def _mud_to_56() -> bool:
    """55 泥潭：两按钮左确认、单按钮确认，直到进 56。"""
    r = D.reader()
    end, clicked, boxes = time.time() + 25, 0.0, 0
    while time.time() < end:
        check_stop("55 泥潭")
        if r.poll_map() == 56:
            return True
        a = D.grab()
        if D.two_btn(a) or D.dlg(a):
            boxes += 1
            D.click(*(TWO_OK if D.two_btn(a) else ONE_OK))
            time.sleep(0.8)
        elif not boxes and time.time() - clicked >= 0.3:
            D.click(*pt(55, "泥潭"))
            clicked = time.time()
        time.sleep(0.1)
    D.save("l55_no56")
    D.say("55 泥潭没进 56")
    return False


def a_luxio() -> bool:
    """露希欧星：54 三块矿 → 55 泥潭 → 56 希欧珊瑚。"""
    if not D.goto_planet("新地图.帕诺星系.露希欧星", 54):
        return False
    ok = True
    for name in ("矿1", "矿2", "矿3"):
        ok = ore(54, name, to=20) and ok
    if not (go(54, 55) and _mud_to_56()):
        return False
    D.map_ready()
    return _coral() and ok


@D.guard_paused()
def _coral() -> bool:
    """56 希欧珊瑚：连点到出框 → 等奖励框。"""
    if poke(*pt(56, "珊瑚"), D.dlg, 15) is None:
        D.save("l56_none")
        D.say("56 点珊瑚没出框")
        return False
    D.click(*ONE_OK)
    D.wait(lambda a: not D.dlg(a), 2)
    # 奖励框来得慢，要在 56 等到再走，中途切图会丢
    n = D.clear_dialogs(quiet=2.0, first_to=25)
    D.say(f"56 希欧珊瑚奖励框 {n} 个")
    if not n:
        D.save("l56_no_reward")
    return bool(n)


# ---------- 其它星系和飞船 ----------

@D.guard_paused()
def pray_arrows(need: int = 4, max_clicks=None) -> bool:
    """339 遗忘领域：三个箭头轮流点，拿够 need 个「放入储存箱」的奖励就停。

    每下都出框但拿不够，是今天的次数已经用完，也算做完。
    """
    max_clicks = max_clicks or DATA["遗忘领域最多点"]
    got = 0
    for k in range(max_clicks):
        check_stop("遗忘领域")
        D.click(*pt(339, f"箭头{k % 3 + 1}"))
        a = D.wait(D.dlg, 8)
        if a is None:
            D.save("p339_none")
            D.say("遗忘领域：箭头没出框")
            return False
        got += bool(D.map_probe("储存箱", 339, a=a))
        D.click(*ONE_OK)
        D.wait(lambda a: not D.dlg(a), 3)
        if got >= need:
            D.say(f"遗忘领域：点 {k + 1} 下拿到 {got} 个")
            return True
    D.say(f"遗忘领域：点满 {max_clicks} 下，只拿到 {got} 个，当作今天已经领过")
    return True


def a_karan() -> bool:
    """卡兰星系：325 黄晶矿 → 328 甲烷 → 333 → 339 遗忘领域。"""
    if not D.goto_other_galaxy("卡兰星系", "艾迪星", 325):
        return False
    ok = ore(325, "黄晶矿", to=20)
    if not D.goto_planet("新地图.卡兰星系.斯科尔星", 328):
        return False
    ok = ore(328, "甲烷", to=20) and ok
    return bool(D.goto_planet("新地图.卡兰星系.普雷空间站", 333) and go(333, 339) and pray_arrows() and ok)


@D.guard_paused()
def ship_room(key: str, target: int, name: str) -> bool:
    """尼尔号舱室：进图 → 点一次 → 奖励框。"""
    if not D.goto_planet(key, target):
        return False
    D.click(*pt(target, name))
    a = D.wait(D.dlg, 10)
    if a is None:
        D.save(f"room_none_{name}")
        D.say(f"{name}：没出框")
        return False
    D.save(f"room_{name}", a)
    D.clear_dialogs(quiet=1.0)
    D.say(f"{name}：OK")
    return True


def _capsule_claim() -> None:
    """发明室每月一个超能胶囊：位置还没学，到期只截图记一笔，不点。"""
    from pilot.modes import monthly

    if monthly.due("capsule"):
        D.save("capsule_todo")
        monthly.note_fail("capsule", "超能胶囊位置还没学")


def a_rooms() -> bool:
    """发明室经验 → 船长室赛尔豆 → 瞭望露台扭蛋牌。一间失败不影响下一间。"""
    ok = ship_room("新地图.发明室", 107, "经验收集器")
    if ok:
        _capsule_claim()
    ok = ship_room("新地图.船长室", 4, "赛尔豆") and ok
    return ship_room("新地图.瞭望露台", 103, "扭蛋盘") and ok


def a_tuoti_enter() -> bool:
    """罗格星系拓梯星 429 → 精灵欢乐谷 40510。"""
    return bool(D.goto_other_galaxy("罗格星系", "拓梯星", 429) and go(429, 40510))


# ---------- 储存箱（只看，不用任何道具） ----------

def _open_box() -> bool:
    b = D.grab()
    D.ck("新系统.储存箱")
    if D.wait_box_change(b, tuple(DATA["储存箱"]["面板区"]), 5) is None:
        D.save("box_not_open")
        D.say("储存箱没开")
        return False
    time.sleep(0.8)
    return True


def _close_box() -> None:
    D.click(*DATA["储存箱"]["关闭"])
    time.sleep(0.5)


@D.guard_paused()
def read_box_beans() -> tuple:
    """读储存箱左下角的赛尔豆数。返回 (数 或 None, 截图)；读两次一致才算。"""
    from pilot.modes.weekly import read_digits

    if not _open_box():
        return None, None
    a = D.grab()
    shot = D.save("box_beans", a)
    box = DATA["储存箱"]["赛尔豆数字框"]
    n = again = None
    if box:
        n, again = read_digits(a, tuple(box)), read_digits(D.grab(), tuple(box))
    else:
        D.say("储存箱赛尔豆数字的位置还没量，只截图")
    _close_box()
    if n != again:
        D.say(f"储存箱赛尔豆两次读数不一致 {n} / {again}")
        return None, shot
    return n, shot


@D.guard_paused()
def scan_invincible_capsule(close: bool = True) -> tuple:
    """储存箱第 2 个标签第 1 页有没有无敌精灵胶囊。返回 (True/False/None 看不出来, 截图)。"""
    icon, c = "wudi_capsule_icon.png", DATA["储存箱"]
    if not _open_box():
        return None, None
    D.click(*c["第2标签"])
    a = D.wait(lambda a: find_tpl(a, icon, c["格子区"]) is not None, 3)
    shot = D.save("box_capsules", a if a is not None else D.grab())
    found = a is not None
    if not found and not os.path.isfile(os.path.join(DATA_DIR, "templates", icon)):
        D.say("缺无敌精灵胶囊的图标模板，看不出有没有")
        found = None
    else:
        D.say("无敌精灵胶囊", "有" if found else "没有")
    if close:
        _close_box()
    return found, shot


# ---------- 顺序 ----------

def _other(module: str, func: str):
    """别的模块里的一步，用到时才引用，省得互相引用。"""
    def step(**kw):
        import importlib

        with D.guard_paused():          # 对战、放生、小游戏都自己看框
            return getattr(importlib.import_module(f"pilot.modes.{module}"), func)(**kw)
    step.__name__ = func
    return step


def a_timers() -> bool:
    from pilot.modes.timers import run_if_due

    with D.guard_paused():
        return run_if_due(D.say) is not False


STEPS = [
    ("refresh", a_refresh), ("follow", a_follow), ("timers", a_timers),
    ("yilu", _other("yilu", "a_yilu_step")), ("yilu_release", _other("yilu", "a_yilu_release")),
    ("lanlan", _other("lanlan", "a_lanlan")), ("tower", _other("tower", "a_tower")),
    ("signin", a_signin), ("camp", a_camp), ("summon", a_summon_nono), ("kloss", a_kloss), ("ocean", a_ocean),
    ("yiyou", a_yiyou), ("volcano", a_volcano), ("twins", a_twins), ("helka", a_helka), ("yunxiao", a_yunxiao),
    ("luxio", a_luxio), ("karan", a_karan), ("rooms", a_rooms), ("tuoti", a_tuoti_enter),
    ("stone", _other("happy_valley", "a_stone_game")), ("rocket", _other("happy_valley", "a_rocket_game")),
    ("swim", _other("happy_valley", "a_swim_game")), ("cdk", _other("cdk", "a_cdk")),
]


def _run_step(name: str, step, release: bool) -> bool:
    """跑一块。程序错误只算这一块失败；停止文件（Stopped）照常往外抛。"""
    try:
        return bool(step(release=release, dry=not release) if name == "yilu_release" else step())
    except Exception as e:
        D.say(f"{name} 出错：{type(e).__name__} {e}")
        return False


def _cut_off(guard) -> str:
    """中途断了的原因：被踢回登录页，或者一个框怎么点都在。没断是空串。"""
    return "回到了登录页" if D.kicked() else f"{guard.stuck}点不掉" if guard.stuck else ""


def _run_steps(steps, guard, timers: bool, release: bool):
    """一块一块跑，断了就重新登录、从断的那块接着。返回失败的块；没法接着跑返回 None。"""
    failed = []
    for name, step in steps:
        for again in (False, True):
            check_stop(name)
            why = "" if name == "refresh" else "过了北京 06:00" if D.nier_restart_due() else _cut_off(guard)
            if why:
                D.save("daily_cut_off")
                D.say(f"{why}，重新登录后接着 {name}")
                with D.guard_paused():
                    ok = a_relogin(timers)
                guard.stuck = ""
                if not ok:
                    D.save("fail_relogin")
                    D.say("重新登录失败，停")
                    return None
            D.say(f"===== {name} =====")
            ok = _run_step(name, step, release)
            if ok or again or name == "refresh" or not _cut_off(guard):
                break
            D.say(f"{name} 做到一半断了，这块重做")
        if ok:
            continue
        D.save(f"fail_{name}")
        if name in ("refresh", "follow"):
            D.say(f"{name} 失败，停在这里")
            return None
        D.say(f"{name} 失败，跳过，接着下一块")
        failed.append(name)
        D.clear_dialogs(quiet=0.8)
    return failed


def run(start: str = "refresh", until: str = "cdk", release=None) -> bool:
    """从 start 跑到 until（两头都含）。返回 True = 走完了（中间可以有跳过的块），False = 半路停下。

    release=False：不放生，但那一步顺带的岚岚准备照做。不传时按 release.release_off 的规则定。
    """
    from pilot.modes.release import release_off

    if release is None:
        release = not release_off()
    names = [n for n, _ in STEPS]
    if start not in names or until not in names or names.index(start) > names.index(until):
        D.say(f"没有这一段：{start} → {until}。可用：{' '.join(names)}")
        return False
    timers = not start.startswith("yilu")      # 单独跑依卢时不插计时任务
    BAG.update(ready=None, opens=0)
    with D.dialog_guard() as guard:
        failed = _run_steps(STEPS[names.index(start):names.index(until) + 1], guard, timers, release)
    if failed is None:
        return False
    D.say("完成，地图", D.last_map(), "；失败/跳过：", " ".join(failed) or "无", f"；背包共打开 {BAG['opens']} 次")
    return True


def main(argv=None) -> int:
    """退出码：0 = 走完，1 = 半路停下。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    release = False if "--no-release" in argv else None
    words = [a for a in argv if not a.startswith("--")]
    try:
        return 0 if run(*words[:2], release=release) else 1
    except Stopped as e:
        D.say("有停止文件，停：", e)
        return 1


if __name__ == "__main__":
    D.run_main("dailies")

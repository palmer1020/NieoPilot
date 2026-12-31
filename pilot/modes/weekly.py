"""周本：放生 → 实验室金豆福袋（买 4 个并用掉）→ 瞭望露台金豆 5 次 → 苏克金豆兑换 10 次 → 贾斯汀。

一周从北京周六 00:00 算。做成一步记一步，重跑时跳过做过的。大师杯也属于周本，但由排程在巅峰之后单独跑，
这里只在 weekly_complete 里看它打完没有。

命令行：python -m pilot.modes.weekly look          每一处只打开看一眼，不买不打
       python -m pilot.modes.weekly weekly        整套，大号默认不放生（见 release.release_off）
       python -m pilot.modes.weekly status        本周做到哪了（不碰游戏）
       python -m pilot.modes.weekly <单步名>        只做一步，名字见 STEP_NAMES
"""
import datetime as dt
import json
import os
import sys
import time

import numpy as np

from pilot.base.clock import beijing_now
from pilot.base.config import DATA_DIR, LOGS_DIR
from pilot.base.stop import Stopped, check_stop, instance
from pilot.modes import shared as D
from pilot.modes.box_items import FUDAI_STATE, fudai_ready, read_digits, shifted_template, use_fudai
from pilot.see.dialogs import TWO_KINDS, talk_open, two_xy

with open(os.path.join(DATA_DIR, "weekly.json"), encoding="utf-8") as _f:
    DATA = json.load(_f)
QTY, LAB, SUKE, GOLD, JIASI = DATA["数量框"], DATA["实验室"], DATA["苏克"], DATA["瞭望露台金豆"], DATA["贾斯汀"]
TPL, ONE_OK = DATA["模板位置"], DATA["单键确认"]
CARD_PRICE, CARD_CAP = LAB["牌单价"], LAB["一次最多买"]

WEEK_DIR = os.path.join(LOGS_DIR, "week_done")
STEP_NAMES = ("放生", "金豆福袋", "用福袋", "瞭望露台金豆", "苏克金豆", "贾斯汀")
RELEASE_CATS = ("超能系", "机械系")     # 暗影系留到扭蛋之后，和扭出来的一起放


def seen(a, key: str, *more) -> bool:
    """固定位置的模板对得上。key 是 weekly.json「模板位置」里的名字。"""
    return bool(D.match(a, *TPL[key], *more))


# ---------- 本周做到哪了 ----------

def week_key(now=None) -> str:
    """本周的编号 = 最近一个周六的日期（北京 00:00 换周）。"""
    d = (now or beijing_now()).date()
    return (d - dt.timedelta(days=(d.weekday() - 5) % 7)).isoformat()


def _week_file(key: str) -> str:
    """小号另存一份，免得小号测试把大号的算成做完。"""
    inst = instance()
    return os.path.join(WEEK_DIR, f"{key}.json" if inst == "main" else f"{key}_{inst}.json")


def week_done(key=None) -> dict:
    """本周做完了哪些。文件坏了会抛错：当成空的就会重复花豆。"""
    try:
        with open(_week_file(key or week_key()), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def _week_mark(step: str, val, key=None) -> None:
    key = key or week_key()
    os.makedirs(WEEK_DIR, exist_ok=True)
    data = {**week_done(key), step: val}
    path = _week_file(key)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(path + ".tmp", path)


def weekly_steps_done() -> bool:
    """本文件管的六步都做完了。放生关着的时候，那一步不算欠着。"""
    from pilot.modes.release import release_off

    d = week_done()
    return all(d.get(k) or (k == "放生" and release_off()) for k in STEP_NAMES)


def weekly_complete() -> bool:
    """整个周本做完：六步 + 大师杯。"""
    from pilot.modes import master_cup

    return weekly_steps_done() and not master_cup.remaining()


# ---------- 点 NPC、数量框 ----------

def npc_open(xy, probe, name: str = "NPC", to: float = 15.0, gap: float = 0.3, drift: int = 0) -> bool:
    """反复点 xy（可在四周 drift 像素轮着点），直到 probe(画面) 成立。"""
    spots = [(0, 0)] + ([(-drift, 0), (drift, 0), (0, -drift), (0, drift)] if drift else [])
    end, i = time.time() + to, 0
    while time.time() < end:
        check_stop(name)
        if probe(D.grab()):
            return True
        dx, dy = spots[i % len(spots)]
        D.click(xy[0] + dx, xy[1] + dy)
        i += 1
        time.sleep(gap)
    if probe(D.grab()):
        return True
    D.save(f"npc_fail_{name}")
    D.say(f"点 {name} {to:.0f} 秒没打开")
    return False


def qty_box(a) -> bool:
    """填数量的框：中间白色输入框，两侧深蓝底，下面两个蓝按钮。"""
    a = np.asarray(a).astype(int)
    if float((a[342:366, 562:632].min(2) > 235).mean()) < 0.85:
        return False

    def dark(x0, x1):
        p = a[342:366, x0:x1]
        return float(((p[..., 2] - p[..., 0] > 50) & (p.sum(2) < 450)).mean()) > 0.2

    def blue(x0, x1):
        p = a[465:488, x0:x1]
        return float(((p[..., 2] > 150) & (p[..., 2] - p[..., 0] > 60)).mean()) > 0.35

    return dark(517, 543) and dark(652, 680) and blue(460, 535) and blue(650, 725)


def buy_dialog(a) -> bool:
    """扭蛋牌的购买框：数量框，而且框里画着扭蛋牌。"""
    return qty_box(a) and seen(a, "buy_coin")


def buy_fail(a) -> bool:
    """「购买失败」单键框。"""
    return seen(a, "buy_fail")


def set_qty(n: int) -> None:
    """清掉原来的数，填上 n。"""
    D.click(*QTY["输入框"])
    time.sleep(0.3)
    D.type_digits(str(n), clear=7)
    time.sleep(0.6)


def read_qty():
    return read_digits(D.grab(), tuple(QTY["数字区"]))


def cancel_qty() -> None:
    D.click(*QTY["取消"])
    time.sleep(0.6)


def confirm_qty() -> bool:
    """点数量框的「确认」并等它关掉。不等的话，后面清框会把数量框当两键框点了取消。"""
    for _ in range(2):
        D.click(*QTY["确认"])
        if D.wait(lambda a: not qty_box(a), 3) is not None:
            return True
    D.save("qty_box_stuck")
    D.say("数量框点了确认没关")
    return False


def _close_result(is_open, times: int = 5) -> bool:
    """点单键框的「确认」直到 is_open(画面) 不成立。"""
    for _ in range(times):
        if not is_open(D.grab()):
            return True
        D.click(*ONE_OK)
        time.sleep(0.8)
    return not is_open(D.grab())


# ---------- 实验室商店 ----------

def lab_shop_open(a) -> bool:
    """商店开着。重开会停在上次那页，所以三页的名字认到一个就算。"""
    return any(seen(a, k) for k in ("shop_p1", "shop_card", "shop_fudai"))


def open_lab_shop() -> bool:
    return bool(D.goto_planet("新地图.实验室", LAB["地图"])
                and npc_open(LAB["商店"], lab_shop_open, "实验室商店", 15, gap=0.6))


def close_lab_shop() -> None:
    D.click(*LAB["关闭"])
    time.sleep(0.8)


def shop_flip_to(key: str) -> bool:
    """翻到有这件商品的那一页（往后两页，再往前两页）。没找到返回 False，这时不要点购买。"""
    if seen(D.grab(), key):
        return True
    for side in ("下一页", "下一页", "上一页", "上一页"):
        check_stop("翻商店")
        D.click(*LAB[side])
        if D.wait(lambda a: seen(a, key), 1.5) is not None:
            return True
    D.save("lab_item_not_found")
    D.say(f"实验室商店没翻到 {key}")
    return False


def _open_card_dialog() -> bool:
    """打开商店 → 翻到扭蛋牌 → 弹出购买框。不成时商店已关。"""
    if not open_lab_shop():
        return False
    if shop_flip_to("shop_card"):
        D.click(*LAB["扭蛋牌按钮"])
        if D.wait(buy_dialog, 5) is not None:
            return True
        D.save("lab_no_buy_dialog")
        D.say("点了扭蛋牌没弹出认识的购买框，不买")
    close_lab_shop()
    return False


def _max_cards():
    """填 99999，游戏会自动改成最多能买的张数；读不出返回 None。"""
    set_qty(99999)
    mx = read_qty()
    if mx is None:
        D.save("lab_qty_unread")
        D.say("最多能买几张读不出")
    return mx


def buy_cards(target: int, confirm: bool = True):
    """购买框开着时买 target 张（不超过买得起的）。返回 (最多可买, 买到的张数)；张数 None = 没买或结果不明。"""
    if not buy_dialog(D.grab()):
        return None
    mx = _max_cards()
    if mx is None:
        cancel_qty()
        return None
    n = min(mx, target, CARD_CAP)
    if n <= 0:
        cancel_qty()
        return mx, 0
    set_qty(n)
    got = read_qty()
    if got != n:
        D.save("lab_qty_mismatch")
        D.say(f"想买 {n} 张，框里读到 {got}，不买")
        cancel_qty()
        return mx, None
    if not confirm:
        cancel_qty()
        return mx, 0
    if not confirm_qty():
        return mx, None

    def boxed(a):       # 第 2 页中间的商品会被当成单键框，先排除
        return buy_fail(a) or (not seen(a, "shop_mid") and D.dialog_kind(a) is not None)

    a = D.wait(boxed, 5)
    D.save("lab_buy_result", D.grab() if a is None else a)
    if a is None:
        D.say("买牌后没看到结果框，当作结果不明")
        return mx, None
    failed = buy_fail(a)
    _close_result(boxed)
    return mx, 0 if failed else n


def _lab_buy_once(target: int, confirm: bool = True):
    """开商店买一次，关商店。返回买到的张数；没买成或结果不明返回 None。"""
    if not _open_card_dialog():
        return None
    r = buy_cards(target, confirm)
    close_lab_shop()
    return r[1] if r else None


def lab_buy_cards(target: int, confirm: bool = True) -> int:
    """买 target 张扭蛋牌，一次最多 5000 张。返回确认买到的张数；中途买不到就停。"""
    total = 0
    while total < target:
        check_stop("买牌")
        n = _lab_buy_once(min(target - total, CARD_CAP), confirm)
        if not n:
            break
        total += n
    D.say(f"扭蛋牌买到 {total}/{target} 张")
    return total


def lab_read_beans():
    """看手上的豆最多能买几张牌（×600 ≈ 赛尔豆），不买。读不出返回 None。"""
    if not _open_card_dialog():
        return None
    mx = _max_cards()
    cancel_qty()
    close_lab_shop()
    return mx


def buy_fudai(n: int = LAB["福袋每周"]) -> str:
    """福袋那页开着时买 n 个。返回 bought / already（本周买过）/ unverified（没买或结果不明）。"""
    D.click(*LAB["福袋按钮"])
    if D.wait(qty_box, 3) is None:
        D.save("fudai_no_qty")
        return "unverified"
    set_qty(n)
    got = read_qty()
    if got != n:
        D.save("fudai_qty")
        D.say(f"福袋要买 {n} 个，框里读到 {got}，不买")
        return "unverified"
    if not confirm_qty():
        return "unverified"

    def boxed(a):
        return buy_fail(a) or (not qty_box(a) and D.dialog_kind(a) is not None)

    a = D.wait(boxed, 4)
    D.save("fudai_buy_result", D.grab() if a is None else a)
    if a is None:
        D.say("买福袋后没看到结果框")
        return "unverified"
    already = buy_fail(a)
    _close_result(boxed)
    return "already" if already else "bought"


def lab_buy_fudai() -> str:
    """去实验室买本周的 4 个金豆福袋。返回 bought / already / fail。"""
    if not open_lab_shop():
        return "fail"
    r = buy_fudai() if shop_flip_to("shop_fudai") else "fail"
    if r == "unverified":
        D.reconnect()       # 数量框可能还开着，刷新最干净
        return "fail"
    close_lab_shop()
    return r


def use_fudai_week() -> bool:
    """把本周买的 4 个福袋用掉。用够 4 个才算完成。

    翻完储存箱没找到：以前就买过的（可能手动用掉了）算完成；这周程序自己买的不算，下次再找，找过 3 次还没有才算了。
    """
    key = week_key()

    def used() -> int:
        return int(week_done(key).get("金豆福袋_已用", 0))

    left = LAB["福袋每周"] - used()
    if left <= 0:
        return True
    if not fudai_ready():
        D.say("缺金豆福袋的模板，这一步先不做")
        return False
    use_fudai(left, on_used=lambda: _week_mark("金豆福袋_已用", used() + 1, key))
    if used() >= LAB["福袋每周"]:
        return True
    if not FUDAI_STATE["not_found"]:
        return False
    misses = int(week_done(key).get("金豆福袋_没找到", 0)) + 1
    _week_mark("金豆福袋_没找到", misses, key)
    D.save("fudai_not_found")
    D.say(f"福袋只用了 {used()} 个，储存箱里没找到剩下的（第 {misses} 次）")
    return week_done(key).get("金豆福袋") != "bought" or misses >= 3


# ---------- 瞭望露台金豆 ----------

def gold_chest_page(a) -> bool:
    """宝箱对话第 1 页。"""
    return shifted_template(a, "gold_portrait_point.png", 205, 421, 10, 12) is not None


def gold_chest_open(a) -> bool:
    return gold_chest_page(a) or seen(a, "gold_pack", 12)


def gold_reward_30(a) -> bool:
    """得到 30 金豆的结果框。"""
    move = shifted_template(a, "gold_reward_point.png", 600, 298, 6, 12)
    if move and shifted_template(a, "gold_reward_point2.png", 583 + move[0], 303 + move[1], 0, 12) is not None:
        return True
    p = np.asarray(a)[285:322, 575:635].astype(int)
    gold = (p[..., 0] > 200) & (p[..., 1] > 120) & (p[..., 1] < 210) & (p[..., 2] < 90)
    return int(gold.sum()) > 60 and D.dialog_kind(a) in ("two", "two2")


def gold_buy(times: int = GOLD["每周"], start: bool = True, on_try=None, on_ok=None) -> int:
    """买 times 次（每次约 30 万赛尔豆换 30 金豆），返回看到奖励框的次数。

    on_try() 在点确认之前调用，on_ok() 在看到奖励之后调用。没看到奖励就刷新并停下，不再试。
    """
    if start and not D.mode_start():
        return 0
    if not D.goto_planet("新地图.瞭望露台", GOLD["地图"]):
        return 0
    ok = 0
    for i in range(times):
        check_stop("瞭望露台金豆")
        if not npc_open(GOLD["宝箱"], gold_chest_open, "宝箱", 15, gap=0.8, drift=8):
            break
        for xy in GOLD["选项"]:
            D.click(*xy)
            time.sleep(0.8)
        a = D.wait(lambda s: D.dialog_kind(s) in TWO_KINDS and not qty_box(s), 5)
        if a is None:
            D.save("gold_no_confirm")
            D.say("宝箱没弹出购买确认框")
            break
        if on_try:
            on_try()
        D.click(*two_xy(D.dialog_kind(a)))
        a = D.wait(gold_reward_30, 8)
        if a is None:
            D.save("gold_no_reward")
            D.say("确认后没看到 30 金豆，不计数，停下待核实")
            D.reconnect()
            break
        D.save(f"gold_reward_30_{i + 1}", a)
        ok += 1
        if on_ok:
            on_ok()
        D.handle_dialogs(two="confirm", quiet=1.0, first_to=1.0)
    return ok


def gold_buy_week() -> bool:
    """本周 5 次，断了接着买剩下的。上次点了确认却不知道结果时不再买，等人核对。"""
    key = week_key()
    pending, count = "瞭望露台金豆_待核实", "瞭望露台金豆_n"
    if week_done(key).get(pending):
        D.say(f"瞭望露台金豆：上次结果不明，核对后把本周记录里的「{pending}」改成 false 再跑")
        return False

    def bought() -> int:
        return int(week_done(key).get(count, 0))

    def ok():
        _week_mark(count, bought() + 1, key)
        _week_mark(pending, False, key)

    left = GOLD["每周"] - bought()
    if left > 0:
        # 点确认前就记「待核实」：中途被停掉也不会重复花豆
        gold_buy(left, start=False, on_try=lambda: _week_mark(pending, True, key), on_ok=ok)
    D.say(f"瞭望露台金豆：本周 {bought()}/{GOLD['每周']}")
    return bought() >= GOLD["每周"]


# ---------- 苏克 ----------

def suke_page(a) -> bool:
    return shifted_template(a, "suke_eyes.png", 240, 460, 18, 25) is not None


def open_suke() -> bool:
    """露希欧星 → 55 → 点开工程师苏克。"""
    if D.last_map() != SUKE["地图"]:
        if not (D.goto_planet("新地图.帕诺星系.露希欧星", 54) and D.goto_click(856, 123, 55, to=20)):
            return False
    return npc_open(SUKE["人"], suke_page, "工程师苏克", 10, drift=8)


def _suke_opt_rows(a) -> list:
    """四行选项各有多少黄字像素。"""
    a = np.asarray(a).astype(int)
    out = []
    for y in SUKE["选项行y"]:
        p = a[y - 8:y + 8, 355:480]
        out.append(int(((p[..., 0] > 200) & (p[..., 1] > 200) & (p[..., 2] < 120)).sum()))
    return out


def suke_confirm_page(a) -> bool:
    """兑换说明页：只有下面两行选项（首页四行都有）。"""
    r = _suke_opt_rows(a)
    return max(r[:2]) < 20 and min(r[2:]) > 100


def suke_gold_exchange(times: int = SUKE["次数"], start: bool = True) -> bool:
    """苏克用赛尔豆换金豆 times 次。只有周六、周日开放；每周次数由游戏限制，重复跑不会多换。"""
    if start and not D.mode_start():
        return False
    if beijing_now().weekday() not in (5, 6):
        D.say("苏克只在周六、周日兑换")
        return False
    if not open_suke():
        return False
    if seen(D.grab(), "suke_not_weekend", 10):
        D.click(*SUKE["我只是看看"])
        D.say("苏克说现在不能兑换")
        return False

    def count_box(a):
        return seen(a, "exchange_count") or qty_box(a)

    D.click(*SUKE["金豆兑换"])
    a = D.wait(lambda s: count_box(s) or suke_confirm_page(s), 4)
    if a is not None and not count_box(a):
        D.click(*SUKE["确定兑换"])
        a = D.wait(count_box, 4)
    if a is None:
        D.save("suke_no_count")
        D.say("苏克没弹出填次数的框")
        return False
    set_qty(times)
    got = read_qty()
    if got != times:
        D.save("suke_qty")
        D.say(f"苏克要换 {times} 次，框里读到 {got}，不换")
        cancel_qty()
        return False
    if not confirm_qty():
        return False
    a = D.wait(lambda s: D.dialog_kind(s) is not None, 4)
    D.save("suke_result", D.grab() if a is None else a)
    if a is None:
        D.say("苏克兑换后没看到结果框")
        return False
    D.handle_dialogs(two="cancel", quiet=1.0, first_to=1.0)
    return True


# ---------- 贾斯汀 ----------

def jiasi_page(a) -> bool:
    return talk_open(a)


def open_jiasi(to: float = 15) -> bool:
    if D.last_map() != JIASI["地图"] and not D.goto_planet("新地图.精灵太空站", JIASI["地图"]):
        return False
    return npc_open(JIASI["人"], jiasi_page, "贾斯汀", to)


def accept_dialog(a) -> bool:
    """「接受 / 取消」框，和玩家邀请是同一种框。"""
    return seen(a, "jiasi_accept") or D.dialog_kind(a) in (*TWO_KINDS, "invite")


def answer_and_accept() -> bool:
    """点三次对话选项，再接受挑战。"""
    for xy in JIASI["选项"]:
        D.click(*xy)
        time.sleep(0.8)
    if D.wait(accept_dialog, 15) is None:
        D.save("jiasi_no_accept")
        return False
    D.click(*JIASI["接受"])
    return D.wait(lambda a: not accept_dialog(a), 3) is not None


def run(max_tries: int = 3, potion: bool = True) -> str:
    """打贾斯汀，最多 max_tries 场。返回 win / lose / escape / timeout / prep_fail / enter_fail / no_battle。

    技能按 lanlan.json「技能串打法.weekly」。potion=False 不喝药。
    """
    from pilot.modes import lanlan

    result = "enter_fail"
    for _ in range(max_tries):
        check_stop("贾斯汀")
        if not D.prep_pets(bag=1, heal=list(JIASI["治疗"]), lead=JIASI["首发"]):
            return "prep_fail"
        for _ in range(3):
            check_stop("贾斯汀接任务")
            if open_jiasi() and answer_and_accept():
                break
            D.clear_dialogs(quiet=1.0, first_to=2.0)
            D.map_ready()
        else:
            return "enter_fail"
        time.sleep(0.5)
        D.click(*JIASI["首领"])
        if D.wait(D.in_battle_panel, 10) is None:
            D.save("wk_no_battle")
            result = "no_battle"
            D.clear_dialogs(quiet=1.0, first_to=1.0)
            continue
        f = lanlan.new_fight()
        f.potion = potion
        result = f.fight_seq("weekly", timeout=600)
        D.say(f"贾斯汀：{result}")
        D.clear_dialogs(quiet=1.0, first_to=3.0)
        if result == "win":
            break
        D.map_ready()
    return result


# ---------- 整套 ----------

def release_weekly() -> bool:
    """放超能系、机械系。暗影系留到扭蛋后。"""
    from pilot.modes import release

    release.run_all(dry=False, cats=list(RELEASE_CATS))
    return release.LAST["problem"] is None


def steps(potion: bool = True) -> dict:
    """{步骤名: (做法, 返回哪些值算做成)}"""
    return {
        "放生": (release_weekly, (True,)),
        "金豆福袋": (lab_buy_fudai, ("bought", "already")),
        "用福袋": (use_fudai_week, (True,)),
        "瞭望露台金豆": (gold_buy_week, (True,)),
        "苏克金豆": (lambda: suke_gold_exchange(start=False), (True,)),
        "贾斯汀": (lambda: run(potion=potion), ("win",)),
    }


def weekly_all(release=None, only=None, potion: bool = True) -> dict:
    """把本周没做的步骤按顺序做完，返回本周记录。一步出错不影响后面；做成才记。

    release=False 或 NIEO_NO_RELEASE=1：跳过放生，也不记成做完。only：只做这些步骤。
    """
    from pilot.modes import release as R

    key, started = week_key(), False
    for name, (f, good) in steps(potion).items():
        check_stop(name)
        if (only and name not in only) or week_done(key).get(name):
            continue
        if name == "放生" and R.release_off(release):
            D.say("这次不放生")
            continue
        if name == "用福袋" and not only and not week_done(key).get("金豆福袋"):
            D.say("福袋还没买到，先不用")
            continue
        if not started and name != "放生":      # 放生自己会先刷新
            if not D.mode_start():
                D.say("周本：进不了游戏")
                break
        if started and not D.back_online():
            D.say("周本：断线后登不上")
            break
        started = True
        for _ in range(2):
            try:
                r = f()
            except Exception as e:
                D.save(f"weekly_err_{name}")
                r = f"出错 {type(e).__name__} {e}"
            if r in good or not D.kicked() or not D.back_online():
                break
            D.say(f"周本 {name}：做到一半断线，这步重做")
        D.say(f"周本 {name}：{r} → {'完成' if r in good else '没成'}")
        if r in good:
            _week_mark(name, r, key)          # 记下结果本身，买到和早就买过要分开
    D.say(f"周本记录：{week_done(key)}")
    return week_done(key)


def weekly_look() -> dict:
    """每一处只打开、核对画面、再关掉，不买不打。返回 {步骤: 对不对}。"""
    if not D.mode_start():
        return {"进游戏": False}
    out = {}
    out["实验室福袋"] = opened = open_lab_shop()
    if opened:
        out["实验室福袋"] = shop_flip_to("shop_fudai")
        D.save("look_lab")
        close_lab_shop()
    out["瞭望露台金豆"] = False
    if D.goto_planet("新地图.瞭望露台", GOLD["地图"]) and npc_open(GOLD["宝箱"], gold_chest_open, "宝箱", 15, 0.8, 8):
        D.click(*GOLD["选项"][0])
        out["瞭望露台金豆"] = D.wait(lambda a: seen(a, "gold_way"), 3) is not None
        D.save("look_gold")
        D.click(*GOLD["还是算了"])
        time.sleep(0.8)
    out["苏克金豆"] = open_suke()
    if out["苏克金豆"]:
        D.save("look_suke")
        D.click(*SUKE["我只是看看"])
        time.sleep(0.8)
    out["贾斯汀"] = open_jiasi()
    if out["贾斯汀"]:
        D.save("look_jiasi")
    D.clear_dialogs(quiet=1.0, first_to=1.0)
    D.say(f"周本只看：{out}")
    return out


def main(argv=None) -> int:
    """退出码：0 = 成，1 = 有没做成的，2 = 命令写错。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if len(argv) == 1 else ""
    try:
        if cmd == "look":
            return 0 if all(weekly_look().values()) else 1
        if cmd == "status":
            D.say(f"{week_key()} 这周：{week_done()}")
            return 0
        if cmd == "weekly":
            weekly_all()
            return 0 if weekly_steps_done() else 1
        if cmd in STEP_NAMES:
            return 0 if weekly_all(only=(cmd,)).get(cmd) else 1
    except Stopped as e:
        D.say(f"已停下：{e}")
        return 1
    D.say("用法：python -m pilot.modes.weekly look | status | weekly | " + " | ".join(STEP_NAMES))
    return 2


if __name__ == "__main__":
    D.run_main("weekly")

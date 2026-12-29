"""精灵欢乐谷 40510 的三个小游戏：石子、火箭、游泳。每天各一次，各得 5 个量子碎片。

出奖励框，或出「今天已经很累了」框（今天做过），都算做完。
"""
import json
import os
import time

import numpy as np

from pilot.base.clock import beijing_now
from pilot.base.config import ROOT
from pilot.base.stop import check_stop
from pilot.modes import dailies
from pilot.modes import shared as D

VALLEY = 40510
PT = {name: tuple(xy) for name, xy in dailies.DATA["地图"][str(VALLEY)].items()}
SHIP_BOX = (230, 205, 325, 265)

# 敲第 1 块石子前先点一下火系发射台：小飞船飞走后这样会直接出奖励框。False = 只老实敲石子
STONE_SHORTCUT = True


def _enter() -> bool:
    return D.last_map() == VALLEY or dailies.a_tuoti_enter()


def tired_today(a) -> bool:
    """「今天已经很累了，明天再来」框：今天的次数用完了。"""
    return dailies.find_tpl(a, "tired_text.png", (400, 300, 800, 380)) is not None


def _finish(a, name: str) -> bool:
    D.say(f"{name}：{'今天已经做过' if tired_today(a) else '出奖励框，完成'}")
    D.save(f"{name}_end", a)
    D.clear_dialogs(quiet=1.0)
    return True


# ---------- 石子 ----------

def bug_ship_px(a) -> int:
    """小飞船位置的亮蓝像素数：停着约 900，飞走后很少。"""
    x0, y0, x1, y1 = SHIP_BOX
    p = a[y0:y1, x0:x1].astype(int)
    return int(((p[..., 2] > 180) & (p[..., 0] < 120) & (p[..., 1] > 120)).sum())


def launch_bug_ship(to: float = 20.0):
    """连点小飞船直到它飞走，石子游戏才开始。飞走返回 True，中途出框返回 "框"，超时返回 False。"""
    first, end = bug_ship_px(D.grab()), time.time() + to
    while time.time() < end:
        check_stop("点小飞船")
        a = D.grab()
        if D.dlg(a):
            return "框"
        if bug_ship_px(a) < max(150, first * 0.2):
            return True
        D.click(*PT["小飞船"])
        time.sleep(0.25)
    return False


def _blue(a, name: str) -> float:
    x, y = PT[name]
    return float(a[y - 3:y + 3, x - 3:x + 3, 2].mean())


def stone_changed(a, k: int, empty) -> bool:
    """第 k 处（1–4）有没有石子。空的藤蔓几乎没有蓝色，石子或蓝虫子在上面时蓝通道涨 50 以上。empty = 开始前的画面。"""
    return any(_blue(a, f"石{k}{s}") - _blue(empty, f"石{k}{s}") > 50 for s in "AB")


def _hit_stones(empty, each: float = 15.0) -> bool:
    """4 处石子依次出现，每处在 A、B 两点之一。A、B 轮流点第 k 处，第 k+1 处连续 2 帧变了才换过去，直到出框。"""
    for k in range(1, 5):
        end, n, seen = time.time() + each, 0, 0
        while time.time() < end:
            check_stop("敲石子")
            a = D.grab()
            if D.dlg(a):
                return True
            seen = seen + 1 if k < 4 and stone_changed(a, k + 1, empty) else 0
            if seen >= 2:
                break
            D.click(*PT[f"石{k}{'AB'[n % 2]}"])
            n += 1
            time.sleep(0.12)
        else:
            D.say(f"石子：第 {k} 处敲了 {each:.0f} 秒没有动静")
            return False
    return False


def a_stone_game() -> bool:
    """草系石子：背包二的丽莎布布跟随 → 点走小飞船 → 敲 4 处石子 → 奖励框。"""
    if not (_enter() and dailies.prep(bag=2, follow="丽莎布布")):
        return False
    time.sleep(1.0)
    empty = D.grab()
    flown = launch_bug_ship()
    if not flown:
        D.save("stone_ship_fail")
        D.say("石子：小飞船没飞走")
        return False
    if flown is True and STONE_SHORTCUT:
        D.click(*PT["发射台"])
        a = D.wait(D.dlg, 6)
        if a is not None:
            return _finish(a, "石子")
    if flown is True and not _hit_stones(empty):
        D.save("stone_timeout")
        return False
    return _finish(D.grab(), "石子")


# ---------- 火箭 ----------

def _red_light(a) -> bool:
    return a[531:539, 200:210, 0].mean() > 230


def a_rocket_game() -> bool:
    """火系火箭：背包一的吉米丽娅跟随 → 点发射台进舱 → 三段灯轮流闪，红灯亮时再点 → 奖励框。"""
    if not (_enter() and dailies.prep(bag=1, follow="吉米丽娅")):
        return False
    time.sleep(1.0)
    D.click(*PT["发射台"])
    a = D.wait(lambda a: D.dlg(a) or _red_light(a) or a[553:561, 175:185, 0].mean() > 230, 8, 0.05)
    if a is None:
        D.save("rocket_nolight")
        D.say("火箭：发射台的灯没亮")
        return False
    if D.dlg(a):
        if tired_today(a):
            return _finish(a, "火箭")
        return _unknown_box(a, "火箭")
    # 红灯每次只亮约 0.13 秒，看到就要立刻点
    if D.wait(_red_light, 5, 0.01) is not None:
        D.click(*PT["发射台"])
    a = D.wait(D.dlg, 10)
    if a is None:
        D.save("rocket_none")
        D.say("火箭：没出奖励框")
        return False
    return _finish(a, "火箭")


def _unknown_box(a, name: str) -> bool:
    D.save(f"{name}_unknown", a)
    D.say(f"{name}：还没开始就弹了不认识的框（可能今天做过了）")
    D.clear_dialogs(quiet=1.0)
    return False


# ---------- 游泳 ----------

def _fish_x(a):
    """水里那只亮蓝精灵的 x；看不到是 None。"""
    p = a[500:620, 440:1010].astype(int)
    xs = np.nonzero((p[..., 2] > 200) & (p[..., 1] < 140) & (p[..., 0] < 60))[1]
    return int(np.median(xs)) + 440 if len(xs) > 40 else None


# (木桩, 鱼游到哪里就提前点它)。第 4 下要等鱼到最右边掉头回来
SWIM_PLAN = (((611, 569), None), ((742, 575), (">=", 680)), ((869, 574), (">=", 815)),
             ((869, 574), ("掉头", 900)), ((735, 594), ("<=", 770)), ((617, 588), ("<=", 660)))


def _fish_ready(x, far, cond) -> bool:
    if x is None:
        return False
    op, limit = cond
    if op == ">=":
        return x >= limit
    return x <= limit and (op == "<=" or far >= 930)


def _swim(trace: list):
    """照 SWIM_PLAN 点 6 下。中途出框返回那一帧，否则 None。"""
    far, t0 = 0, time.time()
    for spot, cond in SWIM_PLAN:
        end, seen = time.time() + 6, []
        while cond and time.time() < end:
            check_stop("游泳")
            a = D.grab()
            if D.dlg(a):
                return a
            x = _fish_x(a)
            seen.append(x)
            trace.append((round(time.time() - t0, 2), x))
            far = max(far, x or 0)
            if _fish_ready(x, far, cond):
                break
            last = seen[-8:]
            if len(seen) >= 10 and None not in last and max(last) - min(last) <= 6:
                break       # 鱼停住了，没到位也点，不然会一直停着
            time.sleep(0.05)
        D.click(*spot)
        trace.append((round(time.time() - t0, 2), list(spot)))
    return None


def a_swim_game() -> bool:
    """水系游泳：背包一的鱼龙王跟随（之后就一直是它）→ 点跳台入水 → 来回点木桩 → 奖励框。"""
    if not (_enter() and dailies.prep(bag=1, follow="鱼龙王")):
        return False
    time.sleep(1.0)
    D.click(*PT["跳台"])
    a = D.wait(lambda a: D.dlg(a) or (_fish_x(a) or 0) >= 575, 8)
    if a is None:
        D.save("swim_nofish")
        D.say("游泳：精灵没跳进水里")
        return False
    if D.dlg(a):
        if tired_today(a):
            return _finish(a, "游泳")
        return _unknown_box(a, "游泳")
    trace: list = []
    a = _swim(trace)
    _log_trace(trace)
    if a is None:
        a = D.wait(D.dlg, 5)
    if a is None:
        D.save("swim_none")
        D.say("游泳：没出奖励框")
        return False
    return _finish(a, "游泳")


def _log_trace(trace: list) -> None:
    """鱼的轨迹记到 logs，用来微调点木桩的时机。"""
    os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
    with open(os.path.join(ROOT, "logs", "swim_traces.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": f"{beijing_now():%m-%d %H:%M}", "trace": trace}, ensure_ascii=False) + "\n")

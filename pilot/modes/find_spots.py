"""给没有刷新点数据的图找点：反复进出，记下每次刷出的毛球在哪，不打。

结果写进 logs/spots_<图>.json，每次刷新存一张截图。核对后再填进 data/maps/wild_modes.json。
"""
import json
import os
import time

import numpy as np

from pilot.act import screen as S
from pilot.act.dialogs import dialog_guard
from pilot.base import accounts
from pilot.modes import wild_maps as W
from pilot.modes import wild_travel
from pilot.modes.new_nieo_loop import NORMAL
from pilot.modes.spawn_scan import NEAR_COLOR, _blob
from pilot.see.battle_view import in_battle_panel
from pilot.see.colors import PAL

SAME_PX = 40            # 离得这么近算同一个点
WATCH_S = 5.0           # 该刷出来以后再看这么久


def new_balls(a, base) -> list:
    """这一帧比基线多出来的毛球 [(颜色, x, y)]。"""
    out = []
    for c in NORMAL | {"橙", "黄", "橄榄", "青", "粉"}:
        now, old = (np.abs(f[60:620] - np.array(PAL[c])).sum(2) <= NEAR_COLOR for f in (a, base))
        m = now & ~old
        for _ in range(3):          # 一次最多刷 3 只
            p = _blob(m, (5, 5), (6, 80), (6, 80), 20)
            if not p:
                break
            x, y = int(p[0]), int(p[1])
            out.append((c, x, y + 60))
            m[max(0, y - SAME_PX):y + SAME_PX, max(0, x - SAME_PX):x + SAME_PX] = False
    return out


def add(spots: list, c: str, x: int, y: int) -> None:
    """并进已有的点，坐标取平均。"""
    for s in spots:
        if abs(s["x"] - x) < SAME_PX and abs(s["y"] - y) < SAME_PX:
            n = s["次数"]
            s["x"], s["y"] = round((s["x"] * n + x) / (n + 1)), round((s["y"] * n + y) / (n + 1))
            s["次数"] = n + 1
            s["颜色"][c] = s["颜色"].get(c, 0) + 1
            return
    spots.append({"x": x, "y": y, "次数": 1, "颜色": {c: 1}})


def find_spots(lp, mid: int, n: int = 20) -> list:
    """进出 n 次，返回找到的点，次数多的在前。"""
    with dialog_guard():
        return _find(lp, mid, n)


def _find(lp, mid: int, n: int) -> list:
    spots, side = [], W.backup(mid)
    if side is None or not wild_travel.goto_home(mid):
        lp.say(f"map{mid} 走不到，或没有备用图")
        return spots
    lp.new_reader()
    cur, wait_s = mid, W.timing()["切图"]
    for k in range(n):
        if k:
            cur, _ = lp.switch(cur, side)
            cur, _ = lp.switch(cur, mid) if cur else (None, None)
        if cur != mid or lp.soft_stopped():
            break
        t = lp.now()
        lp.wait_back_on_map()
        base = lp.rebase()
        best = []
        while lp.now() - t < wait_s + WATCH_S:
            a = lp.grab()
            if in_battle_panel(a):
                lp.say("撞进了战斗，停下")
                return spots
            seen = new_balls(a, base)
            if len(seen) > len(best):
                best = seen
                S.save(f"spots_{mid}_{k + 1}", a)
            time.sleep(0.1)
        for c, x, y in best:
            add(spots, c, x, y)
        spots.sort(key=lambda s: -s["次数"])
        lp.say(f"map{mid} 第 {k + 1} 次：{best}，共 {len(spots)} 个点")
        os.makedirs(accounts.LOGS_DIR, exist_ok=True)
        with open(os.path.join(accounts.LOGS_DIR, f"spots_{mid}.json"), "w", encoding="utf-8") as f:
            json.dump(spots, f, ensure_ascii=False, indent=1)
    return spots

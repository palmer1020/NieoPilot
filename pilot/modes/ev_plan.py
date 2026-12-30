"""刷学习力：算每一项打几场。纯计算，不碰游戏。

高级班一场 9 点，初级班一场 1 点；开着双倍时是 18 和 2。
- 不要的项、超过目标的项要先清掉。清的道具用了收不回来，这里只报出来，不自动用。
- 性格不加成的项，每 4 点能力值才 +1，所以 252 到 255 算一样。刷够就停，刷过一点也行。
- 手上还有双倍场次时，要先把双倍打完，才能打 1 点和 9 点的。
"""
import json
import os
from typing import Dict, Optional

from pilot.base.config import DATA_DIR
from pilot.see.pet_panel import STATS

CAP, TOTAL = 255, 510
KINDS = (18, 2, 9, 1)
# 性格 → ×1.1 的那项
UP = {"固执": "atk", "勇敢": "atk", "顽皮": "atk", "孤独": "atk", "保守": "satk", "冷静": "satk", "马虎": "satk", "稳重": "satk",
      "胆小": "sp", "急躁": "sp", "开朗": "sp", "天真": "sp", "大胆": "def", "悠闲": "def", "调皮": "def", "无虑": "def",
      "沉着": "sdef", "慎重": "sdef", "狂妄": "sdef", "温顺": "sdef"}

with open(os.path.join(DATA_DIR, "pet_ev.json"), encoding="utf-8") as _f:
    SHEET = json.load(_f)["推荐"]


def recommended(pid: int) -> Optional[tuple]:
    """推荐表里这只的 (性格, {项: 点数})。表里没有返回 None。"""
    row = SHEET.get(str(pid))
    return (row[0], dict(zip(("atk", "satk", "sp", "def", "sdef", "hp"), row[1:7]))) if row else None


def _options(cur: int, lo: int, hi: int) -> list:
    """从 cur 刷到 lo~hi 的办法 [(双倍场数, 普通场数, 刷完多少, {18, 2, 9, 1 各几场})]，只留不吃亏的。"""
    out = []
    for n18 in range((hi - cur) // 18 + 1):
        a = cur + 18 * n18
        for n2 in range(min((hi - a) // 2, 13) + 1):
            b = a + 2 * n2
            for n9 in range((hi - b) // 9 + 1):
                c = b + 9 * n9
                n1 = max(0, lo - c)
                if n1 <= 8:
                    out.append((n18 + n2, n9 + n1, c + n1, {18: n18, 2: n2, 9: n9, 1: n1}))
    best = []
    for o in sorted(out, key=lambda o: o[:3]):
        if not any(b[0] <= o[0] and b[1] <= o[1] and b[2] <= o[2] for b in best):
            best.append(o)
    return best


def plan(cur: Dict[str, int], target: Dict[str, int], left: int = 0, up: Optional[str] = None) -> Optional[dict]:
    """返回 {"clear": 要清的项, "stats": {项: 各打几场}, "doubled": 双倍场数, "plain": 普通场数}；刷不出来返回 None。

    left：手上双倍还剩几场，不会用超过它。up：性格加成的项，这一项要刷到正好够。
    """
    target = {s: target.get(s, 0) for s in STATS}
    if sum(target.values()) > TOTAL or any(not 0 <= v <= CAP for v in target.values()):
        raise ValueError(f"目标不合法：{target}")
    clear, choices = [], []
    for s in STATS:
        have, t = cur.get(s, 0), target[s]
        lo, hi = (t, min(CAP, t + 1)) if s == up else (t - t % 4, min(CAP, t - t % 4 + 3))
        if have > hi:
            clear.append(s)
            have = 0
        choices.append((s, _options(have, lo, hi) if have < lo else [(0, 0, have, dict.fromkeys(KINDS, 0))]))
    # 逐项合并：状态 (双倍场数, 总点数) → 普通场数最少的走法
    states = {(0, 0): (0, {})}
    for s, options in choices:
        new = {}
        for (d, pts), (plain, picks) in states.items():
            for od, op, end, n in options:
                key = (d + od, pts + end)
                if key[0] <= left and key[1] <= TOTAL and (key not in new or plain + op < new[key][0]):
                    new[key] = (plain + op, {**picks, s: n})
        states = new
    # 双倍没打完就打不了普通的：两种都要打时，双倍得正好用完
    fine = [(d + p, d, picks) for (d, _), (p, picks) in states.items() if not p or d == left]
    if not fine:
        fine = [(d + p, d, picks) for (d, _), (p, picks) in states.items()]
    if not fine:
        return None
    total, d, picks = min(fine, key=lambda f: f[:2])
    return {"clear": clear, "stats": picks, "doubled": d, "plain": total - d}


def next_step(p: dict, left: int) -> tuple:
    """这一步做什么：("done",)、("clear", 项)、("fight", "9" 或 "1", 项, 场数, 每场点数)、("wait",) = 双倍没用完，剩下的打不了。"""
    if p["clear"]:
        return "clear", p["clear"][0]
    for k in KINDS if left else (9, 1):
        for s, n in p["stats"].items():
            if n[k]:
                if left and k in (9, 1):
                    return ("wait",)
                return "fight", "9" if k in (18, 9) else "1", s, min(n[k], left) if left else n[k], k
    return ("done",)

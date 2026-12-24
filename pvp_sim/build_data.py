"""把工具箱的精灵/技能/克制表整理成模拟器用的一份小 JSON。

用法: python -m pvp_sim.build_data <NieoPilot/data 目录>
输入: toolbox_data/{pet_info.xml,pet_info.json,pet_skill_info.xml,攻击方克制系数.csv,本系加成系数.csv}
      ev_sheet.json (推荐学习力表)
面板数值复用 core/damage_calc.py 的 stat / hp_stat。
"""
from __future__ import annotations

import csv
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from core.damage_calc import hp_stat, stat

OUT = Path(__file__).parent / "data" / "pvp_data.json"

# 每个技能效果吃掉几个参数
ARGN = {1: 0, 2: 0, 3: 0, 4: 3, 5: 3, 6: 1, 7: 0, 8: 0, 9: 2, 10: 1, 11: 1, 12: 1, 13: 1, 14: 1,
        15: 1, 16: 1, 20: 2, 21: 3, 22: 2, 28: 1, 29: 1, 30: 0, 31: 2, 32: 1, 33: 0, 34: 1, 35: 0,
        36: 1, 37: 2, 38: 1, 39: 2, 40: 0, 41: 2, 42: 2, 43: 1, 44: 1, 45: 1, 46: 1, 47: 1, 48: 1,
        49: 1, 50: 1, 51: 1, 52: 1, 53: 2, 54: 2, 55: 1, 56: 1, 57: 2, 58: 1, 59: 2, 60: 2, 61: 0,
        62: 1, 63: 0, 64: 0, 65: 3, 66: 1, 67: 1, 68: 1, 69: 1, 70: 0, 71: 0, 72: 0, 73: 1, 74: 0,
        75: 0, 76: 3, 77: 2, 78: 1, 79: 0, 80: 0, 81: 1, 82: 0, 83: 0, 84: 2, 85: 0, 86: 1, 87: 0,
        88: 2, 89: 2, 90: 2, 91: 1, 92: 2, 93: 2, 94: 1, 95: 1, 96: 0, 98: 2, 101: 1, 102: 0,
        103: 1, 104: 2, 105: 1, 106: 1, 108: 2, 110: 3, 111: 0, 135: 1, 180: 0, 201: 2, 422: 1,
        545: 4, 609: 1, 687: 2, 1635: 2, 1901: 0, 80010: 2, 80012: 2}
MAX_EFF = 7

NATURE = {  # 性格 -> (加成项, 减少项)；0攻 1防 2特攻 3特防 4速
    "孤独": (0, 1), "固执": (0, 2), "调皮": (0, 3), "勇敢": (0, 4), "大胆": (1, 0), "顽皮": (1, 2),
    "无虑": (1, 3), "悠闲": (1, 4), "保守": (2, 0), "稳重": (2, 1), "马虎": (2, 3), "冷静": (2, 4),
    "沉着": (3, 0), "温顺": (3, 1), "慎重": (3, 2), "狂妄": (3, 4), "胆小": (4, 0), "急躁": (4, 1),
    "开朗": (4, 2), "天真": (4, 3)}
EXTRA_LEARN = {70: [10825, 20364]}   # 学习表里没有、要打活动才学到的：雷伊 雷神天明闪、雷神觉醒
EVK = ["atk", "def", "satk", "sdef", "sp"]
BASEK = ["Atk", "Def", "SpAtk", "SpDef", "Spd"]


def _xml(p: Path):
    return ET.fromstring(p.read_text(encoding="utf-8-sig"))


def parse_effects(se: str, args: str) -> list[list[int]]:
    vals = [int(x) for x in args.split()]
    out, i = [], 0
    for e in (int(x) for x in se.split()):
        n = ARGN.get(e)
        if n is None:
            return out + [[-1, e, 0, 0]]  # 没见过的效果：标 -1，方便统计
        a = (vals[i:i + n] + [0, 0, 0])[:3]
        i += n
        out.append([e] + a)
    return out


def choose_moves(pet: dict, moves: dict, stab, eff) -> list[int]:
    """没有真实配招数据时的默认配招：本系主攻 + 补盲 + 先制/强化 + 功能技能。"""
    st = pet["stats"]
    phys = st[1] >= st[3]

    def dmg(m):
        if m["cat"] == 4 or m["pow"] == 0:
            return 0.0
        a = st[1] if m["cat"] == 1 else st[3]
        hits = 1.0
        mult = 1.0
        for e in m["eff"]:
            if e[0] == 31:
                hits = (e[1] + e[2]) / 2
            if e[0] == 20:
                mult *= 0.6
            if e[0] in (6, 72):
                mult *= 0.85
            if e[0] == 5 and e[3] > 0:
                mult *= 0.9
        return m["pow"] * hits * a * stab[m["type"]][pet["type"]] * min(m["acc"], 100) / 100 * mult

    pool = [m for m in dict.fromkeys(pet["learn"]) if m in moves]
    atk = sorted((m for m in pool if dmg(moves[m]) > 0), key=lambda m: -dmg(moves[m]))
    pick: list[int] = atk[:1]

    def util(mid):
        m = moves[mid]
        s = 0.0
        for e, a, b, c in m["eff"]:
            if e == 4 and c > 0:
                want = (0 if phys else 2)
                s += {want: 5.0, 4: 4.0}.get(a, 1.2) * c * b / 100
            elif e == 43:
                s += 9 / max(a, 1) + 3
            elif e in (33, 85):
                s += 6
            elif e in (10, 15, 16, 22, 94) and m["cat"] == 4:
                s += 6 * m["acc"] / 100
            elif e in (11, 12, 14, 13):
                s += 3 * m["acc"] / 100
            elif e in (52, 46, 57, 77, 58, 53, 50, 44):
                s += 3
            elif e == 20:
                s -= 2.5
        return s if m["cat"] == 4 else s * 0.5

    def covers(mid):
        t = moves[mid]["type"]
        base = eff[moves[pick[0]]["type"]] if pick else [1.0] * 17
        return sum(max(0.0, eff[t][d] - base[d]) for d in range(1, 17))

    rest = [m for m in atk if m not in pick]
    if rest:
        top = dmg(moves[rest[0]])
        pick.append(max(rest, key=lambda m: dmg(moves[m]) / top + 0.12 * covers(m)))
    ut = sorted((m for m in pool if m not in pick and util(m) > 0), key=lambda m: -util(m))
    if ut:
        pick.append(ut[0])
    prio = [m for m in atk if m not in pick and moves[m]["pri"] > 0]
    if prio:
        pick.append(prio[0])
    for m in ut[1:] + rest + pool:
        if len(pick) >= 4:
            break
        if m not in pick:
            pick.append(m)
    return pick[:4]


def apply_sets(data: dict) -> list[str]:
    """用天梯玩家录像里抄来的配招和面板覆盖自动挑的那套（data/ladder_sets.json），返回对不上的条目。"""
    src = json.loads((Path(__file__).parent / "data" / "ladder_sets.json").read_text(encoding="utf-8"))
    name = {m["id"]: m["name"] for m in data["moves"]}
    keys = ["体力", "攻击", "防御", "特攻", "特防", "速度"]
    pets = {p["name"]: p for p in data["pets"]}
    bad = []
    for n, s in list(src["sets"].items()) + [(n, dict(moves=m)) for n, m in src["部分"].items()]:
        if n not in pets:
            bad.append(n)
            continue
        p = pets[n]
        got = []
        for m in s["moves"]:
            ids = [x for x in p["learn"] if name[x] == m]
            if ids:
                got.append(ids[0])
            else:
                bad.append(f"{n}:{m}")
        p["moves"] = (got + [m for m in p["moves"] if m not in got])[:4]
        for k, v in s.get("stats", {}).items():
            p["stats"][keys.index(k)] = v
    return bad


def main(root: Path) -> None:
    tb = root / "toolbox_data"
    rows = list(csv.reader((tb / "攻击方克制系数.csv").open(encoding="utf-8-sig")))
    srow = list(csv.reader((tb / "本系加成系数.csv").open(encoding="utf-8-sig")))
    raw = {int(m.get("ID")): m.attrib for m in _xml(tb / "pet_skill_info.xml").iter("Move") if m.get("ID")}
    xp = {int(m.get("ID")): m for m in _xml(tb / "pet_info.xml").iter("Monster") if m.get("ID", "").isdigit()}
    pj = json.loads((tb / "pet_info.json").read_text(encoding="utf-8"))
    sheet = json.loads((root / "ev_sheet.json").read_text(encoding="utf-8"))["sheet"]

    pets, used, skipped = [], set(), []
    for pid, s in sheet.items():
        p = xp[int(pid)]
        used.update(EXTRA_LEARN.get(int(pid), ()))
        for m in p.iter("Move"):
            if int(m.get("ID")) in raw:
                used.add(int(m.get("ID")))
    tused = sorted({int(xp[int(p)].get("Type")) for p in sheet} | {int(raw[m].get("Type", 8)) for m in used}
                   | set(range(1, 17)))
    tid = {t: i + 1 for i, t in enumerate(tused)}
    n = len(tused) + 1
    eff = [[1.0] * n for _ in range(n)]
    stab = [[1.0] * n for _ in range(n)]
    for a in tused:
        for d in tused:
            eff[tid[a]][tid[d]] = float(rows[a][d])
            stab[tid[a]][tid[d]] = float(srow[a][d])
    tnames = [""] + [rows[t][0] for t in tused]

    moves = {}
    for m in used:
        a = raw[m]
        moves[m] = dict(
            id=m, name=a["Name"], cat=int(a.get("Category", 4)), type=tid[int(a.get("Type", 8))],
            pow=int(a.get("Power", 0) or 0), pp=int(a.get("MaxPP", 5)), acc=int(a.get("Accuracy", 100)),
            must=int(a.get("MustHit", 0)), crit=int(a["CritRate"]) if a.get("CritRate") else -1,
            pri=int(a.get("Priority", 0)), failfrom=int(a.get("PVPFailFrom", 0)),
            ctl=int(a.get("PVPAccuracy", 0)), dbl=int(a.get("PwrDouble", 0)),
            eff=parse_effects(a.get("SideEffect", ""), a.get("SideEffectArg", ""))[:MAX_EFF])
    for pid, s in sheet.items():
        p = xp[int(pid)]
        ev = s["ev"]
        if s["nat"] not in NATURE:
            up = dn = -1
        else:
            up, dn = NATURE[s["nat"]]
        st = [hp_stat(int(p.get("HP")), 31, ev.get("hp", 0))]
        for i, (b, k) in enumerate(zip(BASEK, EVK)):
            nat = 1.1 if i == up else 0.9 if i == dn else 1.0
            st.append(stat(int(p.get(b)), 31, ev.get(k, 0), nat))
        pet = dict(id=int(pid), name=p.get("DefName"), cost=pj[pid]["cost"], cls=pj[pid]["petClass"],
                   type=tid[int(p.get("Type"))], stats=st, trait="" if s["trait"] == "-" else s["trait"],
                   learn=[int(m.get("ID")) for m in p.iter("Move")] + EXTRA_LEARN.get(int(pid), []))
        if not 0 <= pet["cost"] < 100:
            skipped.append(pet["name"])
            continue
        pet["moves"] = choose_moves(pet, moves, stab, eff)
        pets.append(pet)
    keep = {m for p in pets for m in p["learn"] if m in moves}
    for p in pets:
        p["learn"] = [m for m in dict.fromkeys(p["learn"]) if m in moves]
    OUT.parent.mkdir(exist_ok=True)
    data = dict(types=tnames, eff=eff, stab=stab, pets=pets, moves=[moves[m] for m in sorted(keep)])
    print("天梯配招对不上：", apply_sets(data))
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"精灵 {len(pets)} 只，技能 {len(keep)} 个，属性 {len(tnames) - 1} 种，跳过 {skipped}")


if __name__ == "__main__":
    if sys.argv[1] == "--sets":     # 只把天梯配招写进现成的 pvp_data.json
        d = json.loads(OUT.read_text(encoding="utf-8"))
        print("天梯配招对不上：", apply_sets(d))
        OUT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    else:
        main(Path(sys.argv[1]))

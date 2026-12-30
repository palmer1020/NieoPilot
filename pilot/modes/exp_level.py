"""经验升级：荣誉大厅的「病态」每周 100 场，把没满级的精灵练到 100。

命令行：python -m pilot.modes.exp_level bag        读背包，看阵容对不对、每只还差多少经验
       python -m pilot.modes.exp_level look       只看：去荣誉大厅打开病态的对话框截图，不打
       python -m pilot.modes.exp_level onehp      闪光波克尔去打皮皮，剩 1 滴血
       python -m pilot.modes.exp_level run [场数]  打，默认打满这周的 100 场
退出码：0 = 这周打满了，或者有一只练满了；1 = 没打成；2 = 命令写错。

打法是用户定的（data/exp_level.json）：
- 背包放 吉米丽娅、该隐、闪光波克尔，加要练的三只：一只没先手，两只有先手。要练的第 1 格技能放好：有先手放先手，没有就放能打伤害的。
- 每场之前，波克尔去克洛斯星一直用技能一打皮皮，赢了自己剩 1 滴血。
- 吉米丽娅自爆 → 该隐那一串 → 波克尔同生共死 → 要练的用技能一收尾，先上没先手的，倒下了再上有先手的。
- 只在北京 6 点到 18 点打。赢了才算次数，练到哪记在 logs/exp_level_<号>.json。
"""
import json
import os
import sys
import time

from pilot.base.clock import beijing_now, nier_day
from pilot.base.config import DATA_DIR, ROOT
from pilot.base.stop import Stopped, check_stop, instance, soft_stop_requested
from pilot.base.store import read_json, write_json
from pilot.modes import lanlan
from pilot.modes import shared as D
from pilot.modes.engage import Got
from pilot.modes.weekly import npc_open
from pilot.see.battle_view import countdown, dead_panel, in_battle_panel, own_dead
from pilot.see.pet_panel import read_number

with open(os.path.join(DATA_DIR, "exp_level.json"), encoding="utf-8") as _f:
    DATA = json.load(_f)
with open(os.path.join(DATA_DIR, "pet_priority.json"), encoding="utf-8") as _f:
    PRIORITY = {int(k): v for k, v in json.load(_f)["等级"].items()}

GIMI, CAIN, BOKE = (p["颜色"] for p in DATA["带队"].values())
TEAM = {p["颜色"]: p["技能"] for p in DATA["带队"].values()}
PIPI = DATA["皮皮"]
INFO_BOX = (620, 140, 980, 520)
FIGHT_MIN = 25          # 打皮皮加一场，最多这么多分钟；离 18 点不到这么久就不开
FAIL_MAX = 5
ONE_HP = 0.05           # 血条短于这个就是只剩 1 滴血


# ---------- 经验 ----------

def total_exp(lv: int) -> int:
    """升到 lv 级一共要多少经验。量过的精灵都是满级 125 万这一条。"""
    return 5 * lv ** 3 // 4


def exp_now(lv: int, need: int) -> int:
    return total_exp(100) if lv >= 100 else total_exp(lv + 1) - need


def fights_left(lv: int, need: int, per_win: int) -> int:
    """还要打几场满级，向下取整（用户定）。"""
    return (total_exp(100) - exp_now(lv, need)) // per_win


# ---------- 进度 ----------

def _state_file() -> str:
    return os.path.join(ROOT, "logs", f"exp_level_{instance()}.json")


def week_key(now=None) -> str:
    """这一周的周一。周一早上 6 点换周。"""
    day = nier_day(now or beijing_now())
    return str(day.fromordinal(day.toordinal() - day.weekday()))


def load_state() -> dict:
    """换了周就把次数清零，练到哪留着。"""
    st = {"week": None, "wins": 0, "per_win": None, "pets": {}, **read_json(_state_file())}
    if st["week"] != week_key():
        st["week"], st["wins"] = week_key(), 0
    return st


def in_hours(spare_min: int = 0, now=None) -> bool:
    """现在，还有 spare_min 分钟之后，都在能打的时段里。"""
    now = now or beijing_now()
    start, end = DATA["几点能打"]
    return start * 60 <= now.hour * 60 + now.minute < end * 60 - spare_min


# ---------- 背包 ----------

def read_bag() -> list:
    """逐格读：[{"slot", "color", "id", "lv", "need", "priority"}]。priority：先手技能学会了没有。"""
    if not D.open_bag():
        return []
    rows = []
    for slot, color in enumerate(D.slot_colors(), 1):
        if color is None or not D.select_slot(slot):
            continue
        a = D.ui_stable(INFO_BOX)
        pid, lv = read_number(a, "id"), read_number(a, "lv")
        rows.append({"slot": slot, "color": color, "id": pid, "lv": lv, "need": read_number(a, "need"),
                     "priority": bool(pid and lv and lv >= PRIORITY.get(pid, 999))})
    return rows


def trainees(rows: list) -> list:
    """要练的几只，先上场的在前：没先手的先上。"""
    return sorted((r for r in rows if r["color"] not in TEAM), key=lambda r: r["priority"])


def wrong(rows: list) -> str:
    """阵容哪里不对；没问题返回空。对战里换人靠颜色，所以六只要六种颜色。"""
    colors, new = [r["color"] for r in rows], trainees(rows)
    if len(rows) != 6 or len(set(colors)) != 6 or not set(TEAM) <= set(colors):
        return f"背包要有吉米丽娅、该隐、闪光波克尔和要练的三只，六种颜色：现在 {colors}"
    if any(r["lv"] is None or r["need"] is None for r in new):
        return "要练的有数字没认准"
    if [r["priority"] for r in new] != [False, True, True]:
        return "要练的要一只没先手、两只有先手：现在 " + "，".join(
            f"{r['id']} {r['lv']} 级{'有' if r['priority'] else '没'}先手" for r in new)
    return ""


def heal(rows: list) -> bool:
    """恢复波克尔以外的。波克尔要留着 1 滴血。"""
    return D.open_bag() and all([D.recover_slot(r["slot"]) for r in rows if r["color"] != BOKE])


# ---------- 打 ----------

def fighter_class():
    """打法。对战循环是唯一那套，这里只写出什么。"""
    WF = D.WF

    class ExpFight(lanlan.fighter_class()):
        boke_down = False

        def _my_turn(self, color) -> bool:
            """主动换上来以后，对方要是动不了，新回合会直接开始，循环看不出来；这里等它能出手。"""
            end, seen = time.time() + 6, 0
            while time.time() < end:
                a = self.grab()
                seen = seen + 1 if WF.own_color(a) == color and in_battle_panel(a) and countdown(a) else 0
                if seen >= 3:
                    return True
                time.sleep(0.15)
            return False

        def boss(self, finishers: list, timeout: float = 600) -> str:
            """打病态。finishers 是要练的几只的颜色，按上场顺序。"""
            order = [GIMI, CAIN, BOKE] + finishers
            used, down, st = dict.fromkeys(order, 0), set(), {"flee": False}

            def next_of(c):
                i = order.index(c) + 1 if c in order else len(order)
                return order[i] if i < len(order) else None

            def on_dead(a):
                c = WF.own_color(a)
                if c == BOKE and in_battle_panel(a) and not dead_panel(a):
                    return False                    # 只剩 1 滴血时血条也是空的
                down.add(c)
                self.boke_down = self.boke_down or c == BOKE
                if c == BOKE and not used[BOKE]:
                    self.emit("波克尔没用出同生共死就倒下了，这场打不赢")
                elif next_of(c):
                    return self.switch_to(next_of(c), dead=True)
                st["flee"] = True
                return self.dead_flee(c, [x for x in reversed(order) if x not in down])

            def act(c):
                seq = TEAM.get(c, [1])
                acted, counted = self.cast(seq[min(used[c], len(seq) - 1)])
                used[c] += counted
                return acted

            def on_round(rnd):
                c = WF.own_color(self.grab())
                if st["flee"] or c not in order:
                    return self.flee(f"回合{rnd} 上场的是 {c}")
                if c == GIMI and used[c]:           # 自爆后要过一会儿血条才空
                    a = D.wait(own_dead, 6)
                    return on_dead(a) if a is not None else False
                if c in TEAM and used[c] >= len(TEAM[c]):
                    n = next_of(c)
                    if not self.switch_to(n, dead=False):
                        return False
                    if self._my_turn(n):
                        act(n)
                    return True
                return act(c)

            return self.play(on_dead, on_round, timeout)

        def one_hp(self, timeout: float = 900) -> str:
            """波克尔打皮皮：一直技能一，每 10 次喝一次 PP 药。"""
            if WF.enemy_color(self.grab()) != PIPI["颜色"]:
                return self.play(lambda a: "dead", lambda rnd: self.flee("不是皮皮"), 120)
            st = {"since": 0}

            def on_round(_rnd):
                if st["since"] >= PIPI["几次技能一喝一次PP药"]:
                    if not self.pp_potion():
                        return False
                    st["since"] = 0
                    return True
                acted, counted = self.cast(1)
                st["since"] = st["since"] + 1 if counted else 0
                return acted

            return self.play(lambda a: "dead", on_round, timeout)

    return ExpFight


def close_boxes() -> None:
    """赢了以后的框：获得经验、升级、新技能点确认，技能替换点取消。"""
    D.handle_dialogs(two="cancel", quiet=1.5, first_to=3)


def _hunt_pipi(tries: int = 4) -> bool:
    """在克洛斯星找一只皮皮打，赢了返回 True。"""
    home = PIPI["地图"]
    lp = D.NewNieoLoop()
    lp.priority = lambda mid: [PIPI["颜色"]]
    lp.escape_only = True                   # 切图路上撞进战斗就逃
    t0 = lp.now() - 1.5
    for _ in range(tries):
        check_stop("找皮皮")
        if lp.engage(t0, "切图", home) is Got.BATTLE:
            res = fighter_class()().one_hp()
            close_boxes()
            if res in ("win", "lose"):
                return res == "win"
            D.map_ready()
        mid = D.last_map()
        for _ in range(3):                  # 去隔壁图转一下，回来就重新刷
            mid, t0 = lp.switch(mid, 11 if mid == home else home)
            if mid is None:
                return False
            time.sleep(1)
            lp.wait_back_on_map()
            if mid == home:
                break
    return False


def make_one_hp() -> bool:
    """波克尔恢复、设首发 → 打赢一只皮皮，剩 1 滴血 → 吉米丽娅换回首发。"""
    if not (D.open_bag() and D.set_first(BOKE) and D.recover_slot(1) and D.close_bag()):
        return False
    if D.last_map() != PIPI["地图"] and not D.goto_planet("新地图.帕诺星系.克洛斯星", PIPI["地图"]):
        return False
    won = _hunt_pipi()
    if not D.open_bag():
        return False
    hp = D.hp_ratios()[0]
    D.say(f"打皮皮{'赢了' if won else '没赢'}，波克尔血条 {hp:.0%}")
    return D.set_first(GIMI) and D.close_bag() and won and hp < ONE_HP


def boss_page(a) -> bool:
    """病态的对话框：「进入挑战」那行黄字出来了。"""
    x0, y0, x1, y1 = DATA["进入挑战黄字"]
    c = a[y0:y1, x0:x1]
    return bool(((c[..., 0] > 200) & (c[..., 1] > 200) & (c[..., 2] < 90)).sum() >= 120)


def open_boss() -> bool:
    if D.last_map() != DATA["地图"] and not D.goto_planet("新地图.荣誉大厅", DATA["地图"]):
        return False
    return npc_open(DATA["病态"], boss_page, "病态")


def enter_boss() -> bool:
    if not open_boss():
        return False
    D.click(*DATA["进入挑战"], ui=True)
    if D.wait(in_battle_panel, 15) is None:
        D.save("exp_no_battle")
        D.say("点「进入挑战」没进战斗")
        return False
    return True


# ---------- 一整套 ----------

def record(st: dict, old: list, new: list, won: bool) -> tuple:
    """记下这一场。返回 (经验涨了没有, 练满的序号)。升级后序号可能变（进化），所以按颜色和格子对。"""
    before = {r["slot"]: r for r in old}
    gains = [exp_now(r["lv"], r["need"]) - exp_now(before[r["slot"]]["lv"], before[r["slot"]]["need"])
             for r in trainees(new) if r["slot"] in before and r["lv"] and r["need"] is not None]
    gain = max(gains, default=0)
    if won and gain > 0:
        st["wins"] += 1
        st["per_win"] = gain
    for r in trainees(new):
        left = fights_left(r["lv"], r["need"], st["per_win"]) if st["per_win"] and r["lv"] and r["need"] is not None else None
        st["pets"][str(r["id"])] = {"lv": r["lv"], "need": r["need"], "还要几场": left, "t": time.strftime("%m-%d %H:%M")}
    write_json(_state_file(), st)
    return gain > 0, [r["id"] for r in trainees(new) if r["lv"] == 100]


def run(limit: int = 0) -> int:
    """打到这周 100 场，或有一只练满。limit：这次最多打几场，0 不限。"""
    st, rows = load_state(), read_bag()
    why = wrong(rows)
    if why:
        D.say(why)
        return 1
    if any(r["lv"] == 100 for r in trainees(rows)):
        D.say("要练的里面有满级的，先换掉")
        return 1
    fail = n = 0
    ready = False                           # 波克尔现在是不是 1 滴血
    while st["wins"] < DATA["每周几场"] and (not limit or n < limit):
        check_stop("病态")
        if soft_stop_requested() or not in_hours(FIGHT_MIN):
            D.say(f"到点了，这周 {st['wins']} 场")
            return 1
        if not heal(rows) or not (ready or make_one_hp()):
            D.say("波克尔没打到 1 滴血，或者恢复没成功")
            return 1
        rows = read_bag()                   # 换过首发，格子变了
        D.close_bag()
        if wrong(rows) or not enter_boss():
            D.say(wrong(rows) or "没进战斗")
            return 1
        f = fighter_class()()
        res = f.boss([r["color"] for r in trainees(rows)])
        n, ready = n + 1, not f.boke_down
        close_boxes()
        D.map_ready()
        now = read_bag()
        if wrong(now):                      # 可能读错一次，也可能进化后换了颜色
            now = read_bag()
        if wrong(now):
            D.save("exp_bag_changed")
            D.say(wrong(now))
            return 1
        gained, full = record(st, rows, now, res == "win")
        rows = now
        D.say(f"第 {n} 场 {res}，这周 {st['wins']}/{DATA['每周几场']}，每场经验 {st['per_win']}")
        if res == "win" and not gained:
            D.say("赢了但经验没涨，多半是精灵包没电，不打了")
            return 1
        if full:
            D.say(f"练满了：{full}")
            return 0
        fail = 0 if res == "win" else fail + 1
        if fail >= FAIL_MAX:
            D.say(f"连着 {fail} 场没赢")
            return 1
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else ""
    limit = argv[1] if len(argv) > 1 else "0"
    if cmd not in ("bag", "look", "onehp", "run") or not limit.isdigit():
        print(__doc__)
        return 2
    try:
        if cmd == "bag":
            rows = read_bag()
            for r in rows:
                D.say(r)
            D.say(wrong(rows) or "阵容可以", "，进度：", load_state())
            return 0
        if cmd == "look":
            ok = open_boss()
            D.say("截图：", D.save("exp_look"))
            return 0 if ok else 1
        if cmd == "onehp":
            return 0 if make_one_hp() else 1
        return run(int(limit))
    except Stopped as e:
        D.say("停：", e)
        return 1


if __name__ == "__main__":
    D.run_main("exp_level")

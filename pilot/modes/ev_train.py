"""刷学习力：精灵学院的训练室，按推荐表或给定的目标把一只精灵的六项刷到位。

命令行：python -m pilot.modes.ev_train read 格子            只读这一格的能力值和学习力，算要打几场，不打
       python -m pilot.modes.ev_train look 9|1 项          只看：进训练室截图，不打。9 高级班，1 初级班
       python -m pilot.modes.ev_train run 格子 [atk=252 sp=252 hp=4]    刷这一格；不写目标就查推荐表
       python -m pilot.modes.ev_train all                  背包里推荐表有的，一只接一只刷
选项：--double N   手上的双倍还剩 N 场（默认 0，不会自己开双倍）
     --as 序号     还没进化的，按这个序号查推荐表
     --skills 3,4  只用这几格技能（默认四格都试，打不动的自己跳过）
项：atk 攻击，satk 特攻，sp 速度，def 防御，sdef 特防，hp 体力。
退出码：0 = 刷完，1 = 没刷完，2 = 命令写错。

不用任何道具：学习力多了要清、双倍没开，都只报出来。计算在 ev_plan.py，位置在 data/ev_train.json。
学习力给最后留在场上的那只，所以要刷的这只倒下就逃跑，不让别的精灵赢。
"""
import datetime as dt
import json
import os
import sys
import time

import numpy as np

from pilot.base.clock import beijing_now
from pilot.base.config import DATA_DIR
from pilot.base.stop import Stopped, check_stop, soft_stop_requested
from pilot.modes import ev_plan as P
from pilot.modes import lanlan
from pilot.modes import shared as D
from pilot.see.battle_view import ENEMY_HP, own_hp, skill_panel_open, skill_states
from pilot.see.pet_panel import STATS, read_ev, read_number, read_panel
from pilot.see.probes import mean_rgb, near

with open(os.path.join(DATA_DIR, "ev_train.json"), encoding="utf-8") as _f:
    DATA = json.load(_f)

CN = dict(zip(STATS, ("攻击", "特攻", "速度", "防御", "特防", "体力")))
MAP, ROOMS, PANEL = DATA["地图"], DATA["训练室"], DATA["面板"]
INFO_BOX = (620, 140, 980, 520)         # 背包右边的信息栏
MISS_MAX = 2            # 一格技能连着打这么多次对方都没掉血，就当打不动
ROUND_MAX = 40
DOUBLED = (18, 2)       # 有双倍时每场加的点数，高级班、初级班
POWER_BACK = (6, 5)     # 北京几点几分精灵包有电
RETRY = 2               # 一场没赢最多再试几次


class Halt(Exception):
    """说清原因就停。"""


def wait_power() -> bool:
    """精灵包没电，等到北京 06:05 重置。等的时候软停返回 False。"""
    now = beijing_now()
    end = now.replace(hour=POWER_BACK[0], minute=POWER_BACK[1], second=0, microsecond=0)
    if end <= now:
        end += dt.timedelta(days=1)
    D.save("ev_no_power")
    D.say(f"打赢了学习力没涨，精灵包没电，等到北京 {end:%m-%d %H:%M} 接着刷")
    while beijing_now() < end:
        check_stop("等精灵包有电")
        if soft_stop_requested():
            return False
        time.sleep(5)
    return True


# ---------- 看 ----------

def foe_hurt(a) -> bool:
    """对方血条露出深红的底。不看橙色少了多少，切画面时整条都会不见。"""
    r = a[31, ENEMY_HP[0]:ENEMY_HP[1]].astype(int)
    return bool((np.abs(r - np.array([74, 33, 33])).sum(1) < 40).mean() > 0.03)


def panel_open(a) -> bool:
    return near(mean_rgb(a, tuple(PANEL["底色"]["框"])), PANEL["底色"]["颜色"], 25)


def in_room() -> bool:
    return D.last_map() in {m for rooms in ROOMS.values() for m in rooms.values()}


# ---------- 背包 ----------

def read_first() -> dict:
    """背包开着，读第 1 格。返回 {"id", "ev", "spares"}，spares 是后面几只的颜色。连着两帧一样才信。"""
    for _ in range(3):
        if not D.select_slot(1):
            break
        a = D.ui_stable(INFO_BOX)
        ev = read_ev(a)
        if ev and ev == read_ev(D.grab()):
            return {"id": read_number(a, "id"), "ev": ev, "spares": [c for c in D.slot_colors(a)[1:] if c]}
        time.sleep(0.5)
    D.save("ev_unread")
    raise Halt("学习力读不稳，截图已存")


def prep(slot: int = 1, heal: bool = True) -> dict:
    """开一次背包：这一格设首发、恢复、读学习力。训练室里的背包没有「设为首发」，那个位置是「放回仓库」。"""
    if slot != 1 and in_room():
        raise Halt("训练室里不能换首发")
    for n in range(3):
        if D.open_bag() and D.set_first(slot) and (not heal or D.recover_slot(1)):
            break
        if n == 2 or not in_room():
            raise Halt("背包打不开、设不了首发，或者恢复没成功")
        D.say("训练室里背包没弄好，走开一步再试")
        D.close_bag()
        step_aside()
    pet = read_first()
    D.close_bag()
    return pet


def bag_ids() -> list:
    """背包六格的序号，读不出是 None。"""
    if not D.open_bag():
        raise Halt("背包打不开")
    out = []
    for slot, color in enumerate(D.slot_colors(), 1):
        out.append(read_number(D.ui_stable(INFO_BOX), "id") if color and D.select_slot(slot) else None)
    return out


# ---------- 走路 ----------

def step_aside() -> None:
    """清掉残留的框，走开一步。"""
    D.handle_dialogs(two="cancel", quiet=0.3)
    D.click(*DATA["走开"])
    time.sleep(1.5)


def leave_room() -> None:
    if not in_room():
        return
    log = D.reader()
    D.click(*DATA["离开"])
    D.handle_dialogs(two="confirm", first_to=6)
    if log.wait_map(MAP, 12) is None:
        D.save("ev_leave_fail")
        raise Halt("没离开训练室")
    D.map_ready()


def open_panel(kind: str) -> None:
    """到精灵学院，打开这一班的「学习力训练室」面板。"""
    leave_room()
    if D.last_map() != MAP and not D.goto_planet("新地图.精灵学院", MAP):
        raise Halt("去不了精灵学院")
    if panel_open(D.grab()):                # 可能是另一个班的，先关
        D.click(*PANEL["关闭"], ui=True)
        if D.wait(lambda a: not panel_open(a), 5) is None:
            raise Halt("训练室面板关不掉")
        time.sleep(0.5)
    before = D.grab()
    D.click(*DATA["辅导员"][kind])
    if D.wait_box_change(before, tuple(PANEL["对话区"]), 10, thr=20) is None:
        D.save(f"ev_npc_{kind}_fail")
        raise Halt("辅导员没弹面板")


def enter(kind: str, stat: str) -> None:
    room = ROOMS[kind][stat]
    if D.last_map() == room:
        return
    open_panel(kind)
    log = D.reader()
    D.click(*DATA["按钮"][stat], ui=True)
    if log.wait_map(room, 12) is None:
        D.save("ev_room_fail")
        raise Halt(f"没进{CN[stat]}训练室")
    D.map_ready()


def start_battle(kind: str, stat: str) -> None:
    """点对手，直到进战斗。刚进训练室时第一下可能没反应。"""
    for n in range(6):
        enter(kind, stat)
        if n:
            step_aside()                    # 人走到对手身上了，再点只会点到自己
        D.handle_dialogs(quiet=0.3)
        D.click(*DATA["对手"])
        if D.wait(D.in_battle_panel, 5) is not None:
            return
    D.save("ev_nobattle")
    raise Halt("点对手没进战斗")


# ---------- 打 ----------

def fighter_class():
    """打法：只上要刷的这只。对战循环用的是唯一那套。"""
    WF = D.WF

    class EvFight(lanlan.fighter_class()):
        def __init__(self, order, bad, spares):
            super().__init__()
            self.order, self.bad, self.spares = order, bad, spares
            self.miss, self.last, self.down = {}, None, False
            self.hurt, self.casts, self.hp, self.no_pp = False, 0, 1.0, False

        def grab(self):
            a = super().grab()
            self.hurt = self.hurt or foe_hurt(a)
            return a

        def pp_potion(self):
            return False                    # 药留着，没 PP 就逃跑去恢复

        def _judge(self) -> None:
            """上一招对方掉血没有。"""
            if self.last is None:
                return
            self.miss[self.last] = 0 if self.hurt else self.miss.get(self.last, 0) + 1
            if self.miss[self.last] >= MISS_MAX:
                self.bad.add(self.last)
                self.emit(f"技能{self.last} 连着 {MISS_MAX} 次没掉血，不用它了")
            self.last = None

        def on_dead(self, a):
            if self.last and self.hp > 0.5:             # 血还多就倒下，多半是自爆类技能
                self.bad.add(self.last)
            self.down = True
            return self.dead_flee(WF.own_color(a), self.spares)

        def on_round(self, rnd):
            if self.down:
                return self.flee("要刷的这只倒下了")
            self._judge()
            if not self._open_panel("对战.切换战斗面板", skill_panel_open):
                return False
            a = self.grab()
            self.hp, states = own_hp(a), skill_states(a)
            left = [n for n in self.order if n not in self.bad and states[n - 1] == "blue"]
            if not left or rnd > ROUND_MAX:
                self.no_pp = any(n not in self.bad for n in self.order)
                return self.flee("没有打得动又有 PP 的技能" if not left else f"{ROUND_MAX} 回合还没打完")
            self.hurt = False
            ok = self.skill(left[0])
            if ok is True:
                self.last, self.casts = left[0], self.casts + 1
            return ok

    return EvFight


class Trainer:
    """刷一只。left = 手上的双倍还剩几场。"""

    def __init__(self, target=None, left: int = 0, as_id=None, skills=(1, 2, 3, 4)):
        self.target, self.left, self.as_id, self.skills = target, left, as_id, list(skills)
        self.up = None
        self.pid = None
        self.bad = {}           # (班, 项) → 打不动的技能格，各训练室的对手不同
        self.cost = 1           # 一场最多出过几招
        self.used = 0           # 恢复以来出了几招
        self.full = None        # 恢复一次够出几招，用光过一次才知道

    def look_up(self, pet: dict) -> None:
        """第一次读到这只时定目标；之后核对还是不是它。"""
        pid = pet["id"]
        if self.pid is None:
            row = P.recommended(self.as_id or pid)
            if self.target is None and row is None:
                raise Halt(f"推荐表里没有 {self.as_id or pid}，要自己写目标")
            if self.target is None:
                self.up, self.target = P.up_of(row[0]), row[1]
        elif pid is not None and pid != self.pid and self.as_id is None:
            raise Halt(f"首发变成 {pid} 了，原来是 {self.pid}")
        self.pid = pid or self.pid

    def step(self, pet: dict) -> tuple:
        self.look_up(pet)
        p = P.plan(pet["ev"], self.target, self.left, self.up)
        if p is None:
            raise Halt(f"现在 {pet['ev']}，目标 {self.target}，算不出打法")
        D.say(f"{self.pid} 现在 {pet['ev']}，目标 {self.target}，还要打双倍 {p['doubled']} 场、普通 {p['plain']} 场")
        return P.next_step(p, self.left)

    def heal(self) -> None:
        prep()
        self.used = 0
        D.map_ready()

    def one(self, kind: str, stat: str, spares) -> None:
        """打赢一场。"""
        bad = self.bad.setdefault((kind, stat), set())
        for _ in range(RETRY + 1):
            order = [n for n in self.skills if n not in bad]
            if not order:
                raise Halt(f"现在带的技能打不动{CN[stat]}训练室的对手，要换技能")
            if self.full and self.full - self.used < self.cost:
                self.heal()
            start_battle(kind, stat)
            f = fighter_class()(order, bad, spares)
            res = f.play(f.on_dead, f.on_round, 400)
            self.used += f.casts
            D.handle_dialogs(two="cancel", quiet=1.5, first_to=3)      # 升级、新技能；技能替换点取消
            D.map_ready()
            if res == "win":
                self.cost = max(self.cost, f.casts)
                if f.hp < DATA["血低于就恢复"]:
                    self.heal()
                return
            D.say(f"{CN[stat]}训练室这场没赢：{res}")
            if res == "timeout":
                break
            if f.no_pp and f.casts:
                self.full = self.used
            self.heal()
        D.save("ev_fight_fail")
        raise Halt(f"{CN[stat]}训练室打不赢")

    def back(self) -> dict:
        """重新登录，找回要刷的这只。"""
        self.used = 0
        if not D.own_team_start():
            raise Halt("重新登录没成功")
        ids = bag_ids()
        if ids.count(self.pid) != 1:
            raise Halt(f"登录后背包 {ids}，找不到 {self.pid}")
        return prep(ids.index(self.pid) + 1)

    def run(self, slot: int) -> bool:
        """刷到位返回 True；软停返回 False。"""
        leave_room()
        pet, sure, waited = prep(slot), False, False
        while True:
            check_stop("刷学习力")
            if D.nier_restart_due() or D.kicked():
                pet, sure = self.back(), False
            what = self.step(pet)
            if what[0] == "done":
                D.say(f"{self.pid} 刷完了：{pet['ev']}")
                return True
            if what[0] == "clear":
                raise Halt(f"{CN[what[1]]}学习力有 {pet['ev'][what[1]]} 点，超过目标，要先清掉。清了收不回来，不自动清")
            if what[0] == "wait":
                raise Halt(f"双倍还剩 {self.left} 场，剩下的要打普通场，得先把双倍用完")
            _, kind, stat, n, per = what
            n = n if sure else 1            # 先打一场，看加的点数对不对
            D.say(f"{CN[stat]}：{'高级' if kind == '9' else '初级'}班 {n} 场，每场 {per} 点")
            won = 0
            try:
                while won < n and not soft_stop_requested():
                    self.one(kind, stat, pet["spares"])
                    won += 1
                    self.left = max(0, self.left - 1)
                new = prep()
            except Halt:
                if not D.kicked():
                    raise
                continue                    # 断线了，上面会重登，按重新读到的数接着算
            self.used = 0
            want = min(per * won, P.CAP - pet["ev"][stat], P.TOTAL - sum(pet["ev"].values()))
            got = new["ev"][stat] - pet["ev"][stat]
            if won and got < want and got % per == 0 and not waited:
                # 精灵包没电了，打赢也不加。没加的那几场不扣双倍
                self.left += won - got // per if per in DOUBLED else 0
                if not wait_power():
                    return False
                pet, sure, waited = self.back(), False, True
                continue
            if got != want:
                raise Halt(f"赢了 {won} 场，{CN[stat]}应该加 {want}，实际加 {got}。"
                           + ("精灵包没电时打赢也不加" if got == 0 else "看看双倍还剩几场，用 --double 写上"))
            if soft_stop_requested():
                return False
            pet, sure, waited = new, True, False


def run_all(left: int, skills) -> bool:
    """背包里推荐表有的，一只接一只刷，最后把首发换回来。刷不了的说清原因，接着下一只。"""
    leave_room()
    ids = bag_ids()
    todo = [i for i in ids if i and P.recommended(i)]
    D.say(f"背包 {ids}，推荐表里有 {todo}")
    for pid in todo:
        now = bag_ids()
        if pid not in now:
            continue
        t = Trainer(left=left, skills=skills)
        try:
            if not t.run(now.index(pid) + 1):
                return False
        except Halt as e:
            D.say(f"{pid} 没刷完：{e}")
            leave_room()
        left = t.left
    now = bag_ids()
    if ids[0] in now:
        D.set_first(now.index(ids[0]) + 1)
    D.close_bag()
    return True


def start(slot=None):
    """开局刷新登录。登录后游戏会打乱格子，所以先记下第 slot 格是谁，登录完再找它在第几格。"""
    ids = bag_ids() if slot else []
    pid = ids[slot - 1] if slot else None
    if slot and (pid is None or ids.count(pid) != 1):
        raise Halt(f"第 {slot} 格是 {pid}，背包 {ids}：序号没读出来，或者有两只一样的")
    if not D.own_team_start():
        raise Halt("开局没弄好")
    if not slot:
        return None
    now = bag_ids()
    if now.count(pid) != 1:
        raise Halt(f"登录后背包 {now}，找不到 {pid}")
    return now.index(pid) + 1


# ---------- 命令行 ----------

def parse(argv: list) -> tuple:
    """拆成 (位置参数, 目标, 选项)。写错抛 ValueError。"""
    plain, target, opt = [], {}, {"--double": "0", "--as": None, "--skills": "1,2,3,4"}
    it = iter(argv)
    for x in it:
        if x in opt:
            opt[x] = next(it, "")
        elif "=" in x:
            k, v = x.split("=", 1)
            if k not in STATS:
                raise ValueError(x)
            target[k] = int(v)
        else:
            plain.append(x)
    skills = [int(n) for n in opt["--skills"].split(",")]
    if not set(skills) <= {1, 2, 3, 4}:
        raise ValueError("--skills")
    return plain, target or None, {"left": int(opt["--double"]), "as_id": opt["--as"] and int(opt["--as"]), "skills": skills}


def main(argv=None) -> int:
    try:
        plain, target, opt = parse(list(sys.argv[1:] if argv is None else argv))
        cmd, args = plain[0], plain[1:]
        if cmd == "look":
            kind, stat = args
            ROOMS[kind][stat]
        elif cmd in ("read", "run"):
            slot = int(args[0])
            if not 1 <= slot <= 6:
                raise ValueError(slot)
        elif cmd != "all":
            raise ValueError(cmd)
    except (ValueError, IndexError, KeyError):
        print(__doc__)
        return 2
    try:
        if cmd == "look":
            enter(kind, stat)
            D.say("训练室截图：", D.save(f"ev_look_{kind}_{stat}"))
            return 0
        if cmd == "read":
            if not D.open_bag() or not D.select_slot(slot):
                return 1
            a = D.ui_stable(INFO_BOX)
            pet = {"id": read_number(a, "id"), "ev": read_ev(a)}
            D.say(read_panel(a))
            if pet["ev"] is None:
                raise Halt("学习力没读出来")
            D.say("下一步：", Trainer(target, opt["left"], opt["as_id"]).step(pet))
            return 0
        slot = start(slot if cmd == "run" else None)
        if cmd == "all":
            return 0 if run_all(opt["left"], opt["skills"]) else 1
        return 0 if Trainer(target, **opt).run(slot) else 1
    except (Stopped, Halt) as e:
        D.say("停：", e)
        return 1


if __name__ == "__main__":
    D.run_main("ev_train")

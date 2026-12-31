"""伊特（471）：北京 20 点到 21 点，在比格星觅食林（414）叫醒吊床上的它，射满 5 发，再点它进战斗。

每一轮：点它叫醒 → 它下树 → 开射击菜单、选准星、射它，做 5 遍 → 点它两下进战斗。
对战用 NewNieoLoop.fight。没弄成就出图再进图，换一种做法；叫得醒的做法接着用，叫不醒的先不用。
每一步的结果写进 logs/ite_<号>_<月日>.jsonl，全程录像在 logs/ite_video/。
"""
import json
import os
import time

import numpy as np

from pilot.act import bag, interact, walk
from pilot.act import screen as S
from pilot.act.dialogs import dialog_guard
from pilot.act.recorder import ScreenRecorder
from pilot.base import accounts, clock
from pilot.base.stop import instance
from pilot.battle import wild_fight as WF
from pilot.modes import wild_travel
from pilot.modes.new_nieo_loop import MAX_RESTARTS, NewNieoLoop
from pilot.see.battle_view import in_battle_panel
from pilot.see.maps import map_pt

STAR, WOOD, HOUR = 404, 414, 20
SHOTS = 5
GIVE_UP_S = 15 * 60         # 大号这么久一场都没进，就结束，让出时间给尼奥
SHOOT_BTN, CROSS = (373, 664), (329, 526)
MENU_WHITE = (419, 615)     # 射击菜单开着时是纯白
HAMMOCK, GROUND = (500, 130, 640, 215), (700, 150, 960, 340)
BUBBLE = (430, 40, 760, 200)
SNORE, SNORE_MIN = (525, 105, 640, 170), 30     # 头顶的橙色 Z。会闪，要连看 3 秒
OFFSETS = [(0, 0), (-12, -4), (10, -8), (-20, 4), (4, 10), (14, 2)]
WAYS = [(off, how) for off in OFFSETS for how in ("single", "double")] + [((0, 0), "mouse")]
WAITS = [6.0, 9.0, 4.0]     # 叫醒后最多等它下树几秒


def _rgb(a, box):
    x0, y0, x1, y1 = box
    b = a[y0:y1, x0:x1].astype(int)
    return b[..., 0], b[..., 1], b[..., 2]


def find_ite(a, box=HAMMOCK, win=40, min_px=40):
    """框里肚子浅绿最密的一块的中心，没有返回 None。树叶太黄、藤蔓偏棕，都不会中。"""
    r, g, b = _rgb(a, box)
    m = ((g > 205) & (b > 150) & (r > 120) & (r < 215) & (g - b > 35) & (g - b < 95) & (g - r > 30)).astype(np.int32)
    c = np.pad(m.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    s = c[win:, win:] - c[:-win, win:] - c[win:, :-win] + c[:-win, :-win]
    iy, ix = np.unravel_index(int(s.argmax()), s.shape)
    if s[iy, ix] < min_px:
        return None
    ys, xs = np.nonzero(m[iy:iy + win, ix:ix + win])
    return int(xs.mean()) + int(ix) + box[0], int(ys.mean()) + int(iy) + box[1]


def snore(a) -> int:
    r, g, b = _rgb(a, SNORE)
    return int(((r > 200) & (g > 120) & (g < 215) & (b < 80)).sum())


def _white(a) -> int:
    return int((np.minimum.reduce(_rgb(a, BUBBLE)) > 235).sum())


def reaction(before, a) -> bool:
    """点完有没有反应：离开吊床，或冒出对话气泡。睡觉时肚子也会被藤蔓挡住，所以还要再看 snore。"""
    return bool(find_ite(before) and not find_ite(a)) or _white(a) - _white(before) > 900


def menu_open(a) -> bool:
    return min(a[MENU_WHITE[1], MENU_WHITE[0]][:3]) >= 245


def go_414() -> bool:
    """走到觅食林并停在落点下方。再往上走会踩到去 419 的传送点。"""
    if S.last_map() != WOOD:
        if not wild_travel.goto_home(STAR):
            return False
        time.sleep(2)
        log = S.reader()
        S.click(*map_pt("去觅食林", STAR))
        if log.wait_map(WOOD, 8) is None:
            return False
        S.click(*map_pt("站位", WOOD))
    walk.map_ready()
    t = S.Timer(3.5)
    while t.left() > 0 and S.last_map() == WOOD:
        S.grab()
        time.sleep(0.2)
    return S.last_map() == WOOD


def reenter() -> bool:
    """出图再进图。"""
    log = S.reader()
    S.click(*map_pt("去419", WOOD))
    log.wait_map(None, 10)
    walk.map_ready()
    return go_414()


class CapsuleFight(WF.WildFight):
    """没有自爆阵容的号：每回合都扔胶囊。不出手的话游戏会自动出招，把它打死。"""

    def _round(self, plan, rnd):
        return self.capsule(self.capsule_order(plan)) if plan == "stay_rare" else super()._round(plan, rnd)


class Ite:
    def __init__(self, lp: NewNieoLoop, any_hour: bool = False):
        self.lp, self.any_hour = lp, any_hour
        self.main = instance() == "main"
        self.good, self.good_miss, self.bad = None, 0, set()
        self.wait_i, self.shoot_miss = 0, 0
        self.round = self.fails = self.restarts = 0
        lp.home, lp.what = WOOD, "ite"
        if not self.main:
            lp.fighter = CapsuleFight

    def note(self, step: str, **kw) -> None:
        os.makedirs(accounts.LOGS_DIR, exist_ok=True)
        now = clock.beijing_now()
        with open(os.path.join(accounts.LOGS_DIR, f"ite_{instance()}_{now:%m%d}.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": f"{now:%H:%M:%S}", "轮": self.round, "步": step, **kw}, ensure_ascii=False) + "\n")

    def in_hour(self) -> bool:
        return self.any_hour or clock.beijing_now().hour == HOUR

    # --- 选做法
    def way(self):
        if self.good:
            return self.good
        if len(self.bad) == len(WAYS):
            self.bad.clear()
        return next(w for w in WAYS if w not in self.bad)

    def woke(self, way, ok: bool) -> None:
        """叫醒成功过的做法偶尔也会失灵，连续两次不行才换。"""
        if ok:
            self.good, self.good_miss = way, 0
            self.bad.discard(way)
            return
        self.good_miss += 1
        if way != self.good or self.good_miss >= 2:
            self.good, self.good_miss = None, 0
            self.bad.add(way)

    # --- 一轮
    def poke(self, xy, how: str) -> bool:
        if how == "mouse":
            return interact._idle_s() >= 60 and bool(S.game().mouse.click_overlay(*xy))
        S.click(*xy)
        if how == "double":
            time.sleep(0.12)
            S.click(*xy)
        return True

    def wake(self, way):
        """点它，等它下树。返回 (有没有醒, 它在树下的位置)。"""
        (dx, dy), how = way
        lp, before = self.lp, self.lp.grab()
        x, y = find_ite(before) or map_pt("吊床", WOOD)
        if not self.poke((x + dx, y + dy), how):
            return False, None
        t, woke = lp.now(), False
        while lp.now() - t < WAITS[self.wait_i]:
            time.sleep(0.3)
            a = lp.grab()
            pos = find_ite(a, GROUND)
            if pos:
                return True, pos
            if not woke and reaction(before, a):
                zs = []
                for _ in range(10):
                    time.sleep(0.3)
                    zs.append(snore(lp.grab()))
                woke = max(zs) < SNORE_MIN
        return woke, None

    def shoot(self, pos) -> bool:
        """开射击菜单、选准星、射它一发。"""
        lp, t = self.lp, self.lp.now()
        while not menu_open(a := lp.grab()):
            if in_battle_panel(a):
                return True
            if lp.now() - t > 15:
                return False
            WF.ui_click(*SHOOT_BTN)
            time.sleep(1.0)
        x, y = find_ite(lp.grab(), GROUND) or pos
        WF.ui_click(*CROSS)
        time.sleep(0.06)
        for i in range(6):          # 准星跟着鼠标走，要先把它带过去
            S.game().mouse.hover_background(x + i, y)
            time.sleep(0.03)
        self.click_twice(x, y, 0.06)
        time.sleep(0.8)
        return True

    @staticmethod
    def click_twice(x, y, gap) -> None:
        S.click(x, y)
        time.sleep(gap)
        S.click(x, y)

    def one_round(self) -> bool:
        """返回有没有进战斗。"""
        lp, way = self.lp, self.way()
        self.round += 1
        lp.wait_back_on_map(8)
        pos = None
        for k in range(SHOTS):
            ok, seen = self.wake(way)
            pos = seen or pos
            if k == 0:
                self.woke(way, ok)
                self.note("叫醒", 做法=list(way), 醒=ok, 树下=seen)
                if not ok:
                    lp.say(f"伊特第 {self.round} 轮：{way} 没叫醒，换做法")
                    return False
            if not self.shoot(pos or map_pt("树下", WOOD)):
                self.note("射击菜单没打开", 发=k + 1)
                S.save("ite_menu")
                return False
            if in_battle_panel(lp.grab()):
                return True
        self.click_twice(*(find_ite(lp.grab(), GROUND) or pos or map_pt("树下", WOOD)), 0.15)
        t = lp.now()
        while lp.now() - t < 12:
            if in_battle_panel(lp.grab()):
                return True
            time.sleep(0.3)
        S.save("ite_no_battle")
        self.note("射完没进战斗", 等下树=WAITS[self.wait_i], 树下=pos)
        self.wait_i = (self.wait_i + 1) % len(WAITS)
        return False

    # --- 打、恢复
    def heal(self) -> bool:
        lp = self.lp
        if self.main:
            return lp.bag_recover(list(lp.pending_recover))
        if not bag.heal_page1(check_page=False):
            return False
        lp.pending_recover = []
        return True

    def battle(self) -> bool:
        """打一场再恢复。返回还能不能接着抓。"""
        lp = self.lp
        lp.stats["battles"] += 1
        mid, _ = lp.fight()
        self.note("战斗", 抓到=lp.stats["caught"], 场=lp.stats["battles"])
        if mid is None:
            return False
        time.sleep(2.5)
        if not lp.wait_back_on_map():
            return False
        return not lp.pending_recover or self.heal() or self.heal()

    # --- 主循环
    def restart(self) -> bool:
        self.restarts += 1
        if self.restarts > MAX_RESTARTS:
            return False
        self.lp.stats["restart"] += 1
        return self.lp.full_restart(STAR) and go_414()

    def run(self) -> dict:
        lp = self.lp
        if not self.in_hour():
            lp.say("伊特只在北京 20 点到 21 点抓，现在不是")
            return dict(lp.stats)
        if lp.in_fight(True):
            return dict(lp.stats)
        if time.localtime().tm_gmtoff != 8 * 3600:
            lp.say("注意：这台电脑不是北京时间，伊特可能进不了战斗")
        with dialog_guard() as lp.guard, ScreenRecorder("ite", os.path.join(accounts.LOGS_DIR, "ite_video")):
            return self.catch()

    def catch(self) -> dict:
        lp = self.lp
        ok = lp.full_restart(STAR) and (self.main or self.heal()) and (go_414() or go_414())
        t0 = lp.now()
        while self.in_hour() and not lp.soft_stopped():
            if not ok:
                ok = self.restart()
                if self.restarts > MAX_RESTARTS:
                    lp.say(f"伊特刷新了 {MAX_RESTARTS} 次还在出问题，结束")
                    break
                continue
            why = lp.lost()
            if why:
                lp.say(f"{why} → 刷新重来")
                ok = False
            elif S.last_map() != WOOD:
                ok = go_414()
            elif self.one_round():
                ok = self.battle()
                if lp.out_of_capsules:
                    lp.say("胶囊用完，结束")
                    break
            else:
                if self.main and not lp.stats["battles"] and lp.now() - t0 > GIVE_UP_S:
                    lp.say("15 分钟一场都没进，今天不抓伊特了")
                    break
                ok = reenter() or go_414()
        lp.say(f"伊特结束 {dict(lp.stats)}")
        return dict(lp.stats)


def run_ite(lp: NewNieoLoop, any_hour: bool = False) -> dict:
    """抓到 21 点、软停或到时长为止。"""
    return Ite(lp, any_hour).run()

"""一轮找怪：拍基线 → 回中立点 → 扫刷新点 → 点目标 → 等进战斗。"""
import enum
import json
import os
import time

from pilot.act.dialogs import guard_paused
from pilot.base import accounts, clock
from pilot.modes import wild_maps as W
from pilot.modes.spawn_scan import battle_flash, color_center, scan_points, scene_changed
from pilot.see.battle_view import in_battle_panel, round_probe
from pilot.see.dialogs import loading_open

LOAD_S = 1.6            # 地图号出现后画面还没稳，基线至少等这么久再拍
LOADING_STUCK_S = 20.0
BATCH_S = 0.3           # 第一只出现后等同一批到齐
CLICK_GAP_S = 0.45
WAIT_S, RARE_WAIT_S = 90.0, 1800.0
LOCK_S, RARE_LOCK_S = 12.0, 25.0    # 稀有可能在远处平台上，绕路要久一点


class Got(enum.Enum):
    BATTLE = "进了战斗"
    MISS = "没进成战斗"
    LATE = "基线拍晚了"
    EDGE_ONLY = "只刷在边缘点"
    NO_TARGET = "没等到稀有"
    INTERRUPT = "元神、孵化或扭蛋到点"
    STUCK = "卡住"
    DAILY_MAX = "当天已到上限"
    STOP = "该收尾了"


class Engage:
    """lp 是 NewNieoLoop；t0 是本轮刷新计时的起点；kind 是「切图」或「逃跑」。"""

    def __init__(self, lp, t0: float, kind: str, mid: int):
        self.lp, self.t0, self.mid = lp, t0, mid
        self.kind, self.spawn_after = kind, W.timing()[kind]
        self.points = W.spawn_points(mid)
        self.colors = lp.priority(mid)
        self.edge = W.rare_only_points(mid)
        self.wander = W.wander(mid)
        self.relay = W.relay(mid)
        self.base = None
        self.seen = {}
        self.t_batch = None
        self.target = None      # (点号, 颜色)
        self.xy = None
        self.t_click0 = None
        self.max_hits = 0

    def run(self) -> Got:
        with guard_paused():        # 这里每一帧都自己看框，还要读框里的字
            return self._run()

    def _run(self) -> Got:
        got = self._take_base()
        if got:
            return got
        self.lp.walk_neutral(self.mid, abort=self.worth_going)
        return self._hunt()

    # --- 基线
    def _take_base(self):
        lp = self.lp
        while lp.now() < self.t0 + LOAD_S:
            time.sleep(0.05)
        t, t_load = lp.now(), None
        while True:
            a = lp.grab()
            if loading_open(a):
                t_load = t_load or lp.now()
                if lp.now() - t_load > LOADING_STUCK_S:
                    return self._stuck("地图加载卡死")
                time.sleep(0.1)
                continue
            t_load = None
            if lp.close_dialog(a):
                if lp.stuck_why:
                    return Got.STUCK
                continue
            if lp.clean_map(a):
                break
            if lp.now() - t > 15:
                lp.say("15 秒没回到干净地图")
                return Got.MISS
            time.sleep(0.06)
        self.base = lp.rebase()
        # 这时可能已经刷出来、混进基线，切走再回来。稀有模式守着不切
        if not lp.rare_only and lp.now() - self.t0 > self.spawn_after - 0.8:
            lp.say(f"map{self.mid} 基线太晚")
            return Got.LATE
        return None

    # --- 看
    def _scan(self, a, me) -> dict:
        return scan_points(a, self.base, self.points, self.colors, me, self.wander)

    def _allowed(self, n, color) -> bool:
        return n not in self.edge or self.lp.is_rare(self.mid, color)

    def worth_going(self, a):
        """回中立点的路上刷出能打的：(点号, 颜色)，没有返回 None。"""
        if scene_changed(a, self.base):
            return None
        return next(((n, c) for n, c in self._scan(a, self.lp.player(a, self.mid)).items() if self._allowed(n, c)), None)

    # --- 找
    def _hunt(self) -> Got:
        lp = self.lp
        wait_s = (W.rare_visit(self.mid) or RARE_WAIT_S) if lp.rare_only else WAIT_S
        lock_s = RARE_LOCK_S if lp.rare_only else LOCK_S
        deadline = lp.now() + wait_s
        prev, last_click = None, 0.0
        while lp.now() < deadline:
            a = lp.grab()
            if battle_flash(a, prev):
                return self._wait_battle()
            prev = a
            if in_battle_panel(a):
                if round_probe(a):
                    return self._entered(None)
                time.sleep(0.1)
                continue
            box = lp.close_dialog(a)
            if lp.stuck_why:
                return Got.STUCK
            if box:
                got = self._target_box(a, box)
                if got:
                    return got
                last_click = 0.0
                continue
            if self.target is None:
                if scene_changed(a, self.base):
                    self.base = lp.rebase()
                    continue
                got = self._interrupted(a)
                if got:
                    return got
            elif self.t_click0 and lp.now() - self.t_click0 > lock_s:
                lp.say(f"map{self.mid} 锁定后 {lock_s:.0f} 秒没进战斗")
                return Got.MISS

            me = lp.player(a, self.mid)
            for n, c in self._scan(a, me).items():
                if n not in self.seen:
                    self.seen[n] = c
                    self._note_spawn(n, c)
                self.t_batch = self.t_batch or lp.now()
            if self.t_batch is None or (self.target is None and lp.now() - self.t_batch < BATCH_S and len(self.seen) < 3):
                continue
            if self._pick(me):
                deadline = max(deadline, lp.now() + lock_s + 1)
            if self.target is None:
                if lp.now() - self.t_batch > 2.0:
                    lp.say(f"map{self.mid} 这一批只刷在边缘点 {sorted(self.seen)}，不去")
                    return Got.EDGE_ONLY
                continue
            if lp.now() - last_click >= CLICK_GAP_S:
                self._click(a, me)
                last_click = lp.now()
                self.t_click0 = self.t_click0 or last_click
        if lp.rare_only and self.target is None:
            return Got.NO_TARGET
        lp.say(f"map{self.mid} 没刷出可点的毛球")
        return Got.MISS

    def _note_spawn(self, n, color) -> None:
        """每个刷出来的点记一行，以后校准刷新点和刷新时间用。"""
        os.makedirs(accounts.LOGS_DIR, exist_ok=True)
        row = {"t": f"{clock.beijing_now():%m-%d %H:%M:%S}", "图": self.mid, "点": n, "颜色": color,
               "几秒后": round(self.lp.now() - self.t0, 2), "从": self.kind}
        with open(os.path.join(accounts.LOGS_DIR, "spawn_events.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _pick(self, me) -> bool:
        """选目标：先比优先级，同级挑近的。已有目标时，只为更高优先级或近 100 以上才换。返回换没换。"""
        ref = me or (600, 450)

        def dist(n):
            x, y = self.points[n]["click"]
            return abs(x - ref[0]) + abs(y - ref[1])

        cands = [(self.lp.kill_rank(self.mid, c), dist(n), n, c) for n, c in self.seen.items() if self._allowed(n, c)]
        if not cands:
            return False
        rank, d, n, c = min(cands)
        if self.target:
            old_n, old_c = self.target
            old = self.lp.kill_rank(self.mid, old_c)
            if n == old_n or not (rank < old or (rank == old and d + 100 < dist(old_n))):
                return False
        self.target, self.xy = (n, c), self.points[n]["click"]
        self.lp.say(f"map{self.mid} 锁定 {c} 刷新点{n} {self.xy}  这一批 {self.seen}")
        return True

    def _click(self, a, me) -> None:
        n, c = self.target
        via = self.relay.get(n)
        if via and me and not upper_floor(me, via) and abs(me[0] - via[0]) + abs(me[1] - (via[1] - 30)) > 45:
            self.lp.click(*via)
            return
        if self.wander:
            self.xy = color_center(a, self.points[n]["scan"][0], c) or self.xy
        self.lp.click(*self.xy)

    # --- 等的时候
    def _interrupted(self, a):
        lp = self.lp
        if lp.soft_stopped():
            return Got.STOP
        if lp.rare_only and lp.every("到点", 5) and (lp.timers_due() or lp.gacha_due()):
            return Got.INTERRUPT
        return Got.STUCK if lp.blocked_check(a, self.mid) else None

    def _target_box(self, a, box):
        """稀有当天抓满后，点它只弹文字框。"""
        lp = self.lp
        if not (lp.rare_only and self.target and box == "1and1" and lp.box_text):
            return None
        text = lp.box_text(a)
        if "背包" in text and "精灵" in text:
            return self._stuck("背包空")
        if "最大" in text:
            self.max_hits += 1
            if self.max_hits >= 2:
                lp.say(f"map{self.mid} 当天已到上限")
                return Got.DAILY_MAX
        return None

    def _stuck(self, why):
        self.lp.stuck_why = why
        self.lp.say(why)
        return Got.STUCK

    # --- 入战
    def _wait_battle(self) -> Got:
        """过场里不点地图，点了会落在战斗界面上。"""
        lp = self.lp
        t = lp.now()
        while lp.now() - t < 6:
            a = lp.grab()
            if in_battle_panel(a) and round_probe(a):
                return self._entered(lp.now() - t)
            time.sleep(0.01)
        lp.say(f"map{self.mid} 过场后 6 秒没出战斗面板")
        return Got.MISS

    def _entered(self, load_s) -> Got:
        self.lp.last_load = load_s
        self.lp.say(f"map{self.mid} 入战成功" + (f"，加载 {load_s:.1f} 秒" if load_s else ""))
        return Got.BATTLE


def upper_floor(me, via) -> bool:
    """有中继点的图分上下两层：人站在中继点时脚下是 y-30，再往上就是上层。"""
    return me[1] < via[1] - 38

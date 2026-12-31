"""唯一的一套对战。野外、稀有、尼奥、岚岚、塔、大师杯、巅峰都用它，各自只写「这一回合做什么」。

- battle_loop 数回合、换阵亡的精灵、判断打完没有；换精灵补位不占回合，主动换才占。
- 每回合 15 秒，不出手游戏会替你出技能一。所以每一步都看画面确认，没点上就在同一回合重做。
- 打完 = 日志出现地图号；结果按最后一个动作判：胶囊 = 抓到，逃跑 = 逃了，技能 = 击败或被击败。
"""
import collections
import os
import shutil
import time
from typing import Callable, List, Optional, Tuple, Union

import numpy as np

from pilot.act import screen
from pilot.base.online_timer import under_12h
from pilot.base.stop import check_stop, instance
from pilot.battle.rules import (CTRL_PP, DAR_CAPSULE_ORDER, GACHA_FLAG, OURS, PP_MAX, capsule_order_for,
                                check_gacha_trigger, helpers, plan_for, rare_species_now, recover_after)
from pilot.see.battle_view import (CAPSULE_ROW1, battle_frame, capsule_panel_open, countdown, dead_panel, enemy_hp,
                                   find_item, in_battle_panel, item_panel_open, own_dead, round_probe,
                                   scan_capsule_slots, skill_panel_open, skill_states, skills_all_grey, switch_icons,
                                   switch_panel_open)
from pilot.see.colors import enemy_color, enemy_color_stable, own_color
from pilot.see.dialogs import (DIALOG_1AND1_CONFIRM, INVITE_CANCEL, TWO_KINDS, dialog_1and1_open, dialog_kind,
                               invite_open, two_xy, victory_open)

__all__ = ["WildFight", "escape_flow", "GACHA_FLAG", "OURS", "PP_MAX", "plan_for"]

STUCK_S = 30.0          # 倒计时一直在或一直不在，超过这么久就是卡死
OFF_MAP_S = 5.0         # 战斗画面没了这么久还没有地图号，按打完处理
KEEP_FILMS = 40
ESCAPE_CLICK = {"one": DIALOG_1AND1_CONFIRM, "invite": INVITE_CANCEL, **{k: two_xy(k) for k in TWO_KINDS}}
NUMBER = {1: "一", 2: "二", 3: "三", 4: "四"}


def now() -> float:
    return time.time() - screen.held_s


def ui_click(x, y) -> None:
    """战斗里点的都是面板，不查地图禁点。"""
    screen.click(x, y, ui=True)


def escape_flow(grab, click, press_escape, poll_map=None, emit=screen.say, tries: int = 3,
                wait: float = 6.0) -> Tuple[bool, Optional[int]]:
    """逃跑：点逃跑键 → 等确认框稳定了点确认 → 点掉「逃跑成功」。返回 (逃成没有, 地图号)。

    出现地图号，或者战斗画面没了而且没有框，就是逃成了。wait 秒没动静从头再来。
    """
    for k in range(tries):
        if dialog_kind(grab()) is None:
            press_escape()
        t, box, gone, clicked = now(), None, None, 0.0
        while now() - t < wait:
            m = poll_map() if poll_map else None
            if m is not None:
                return True, m
            a = grab()
            kind = dialog_kind(a)
            if kind in ESCAPE_CLICK:
                gone = None
                cur = a[280:460, 440:760]
                still = box is not None and np.abs(cur - box).mean() < 3
                box = cur
                if still and now() - clicked > 1.0:         # 框还在弹出时点会被吞掉
                    click(*ESCAPE_CLICK[kind])
                    clicked = now()
            else:
                box = None
                gone = None if battle_frame(a) else gone or now()
                if gone and now() - gone > 0.5:
                    return True, None
            time.sleep(0.06)
        emit(f"第 {k + 1} 次逃跑没成")
    return False, None


class WildFight:
    """f = WildFight(poll_map=reader().poll_map); m = f.run()

    打完后看：caught 抓到没有，outcome 结果，recover 要恢复的精灵颜色，enemy、plan、used 敌方颜色、打法、各色胶囊扔了几个，stuck 卡死，out_of_capsules 胶囊扔不出去。
    mode="rare" 是稀有模式；pp={3: 次数, 4: 次数} 是斯特尔恢复以来用了几次；home 是主图号；dry=True 时不扔胶囊，改逃跑。
    """

    fail_streak = 0         # 连续几场胶囊扔不出去，各场共用
    looked = False          # 这次开跑以后看过还有哪几种胶囊没有

    def __init__(self, grab: Callable = None, click: Callable = None, ck: Callable = None, poll_map: Callable = None,
                 emit: Callable = None, mode: Optional[str] = None, pp: Optional[dict] = None,
                 home: Optional[int] = None, dry: bool = False):
        self._grab = grab or screen.grab
        self.click, self.ck = click or ui_click, ck or screen.ck
        self.poll_map = poll_map or screen.reader().poll_map
        self.emit = emit or screen.say
        self.mode, self.pp, self.home, self.dry = mode, pp, home, dry
        self.caught = self.stuck = self.saw_lose = self.out_of_capsules = False
        self.outcome, self.last_action = "", None
        self.recover: List[str] = []
        self.enemy: Optional[str] = None
        self.plan = ""
        self.used: collections.Counter = collections.Counter()      # 各色胶囊扔了几个
        self._pending_map = None
        self._capsules: Optional[List[str]] = None
        self._film, self._film_t = None, 0.0
        self._controls, self._potion_at = 0, 0
        self._switched = self._turn_over = False       # 这回合主动换了人；换的时候倒计时已经走掉过

    def grab(self):
        a = self._grab()
        if self._film and time.time() - self._film_t >= 0.5:
            self._film_t = time.time()
            self._save_frame(a)
        return a

    # ---------------------------------------------------------------- 一回合里能做的事

    def _acted(self, timeout: float = 3.0) -> bool:
        """刚才那一下生效了：倒计时没了、四格全灰、我方倒下、弹出结果框，或已经回到地图。"""
        t = now()
        while now() - t < timeout:
            m = self.poll_map()
            if m is not None:
                self._pending_map = m
                return True
            a = self.grab()
            if not countdown(a) or own_dead(a) or dialog_1and1_open(a) or skills_all_grey(a):
                return True
            time.sleep(0.05)
        return False

    def _open_panel(self, key: str, is_open) -> bool:
        """切到某个面板，看到它真的出现才算。已经开着就不点。"""
        for _ in range(3):
            a = self.grab()
            if is_open(a):
                return True
            if not countdown(a):
                return False
            self.ck(key)
            t = now()
            while now() - t < 1.0:
                if is_open(self.grab()):
                    return True
                time.sleep(0.05)
        return False

    def skill(self, n: int) -> Union[bool, str]:
        """出技能 n。那一格没 PP 时改喝 PP 药，返回 "pp"：技能 n 这回合没出。"""
        for _ in range(3):
            if not self._open_panel("对战.切换战斗面板", skill_panel_open):
                a = self.grab()
                if skills_all_grey(a) and not own_dead(a):
                    return True             # 这回合已经出过招
                self.emit("技能面板没打开")
                self._dbg("skill_panel")
                continue
            if skill_states(self.grab())[n - 1] == "grey":
                self.emit(f"技能{NUMBER[n]}没 PP 了，喝 PP 药")
                return "pp" if self.pp_potion() else False
            self.last_action = "skill"
            for _ in range(3):
                self.ck(f"对战.使用技能{NUMBER[n]}")
                if self._acted(1.2):
                    return True
                if not skill_panel_open(self.grab()):
                    break
            if self._acted():
                return True
        return False

    def _drink(self, name: str) -> bool:
        for _ in range(2):
            if not self._open_panel("对战.道具.切换道具面板", item_panel_open):
                self.emit("道具面板没打开")
                self._dbg("item_panel")
                continue
            self._mouse_away()
            xy = find_item(self.grab(), name)
            if xy is None:
                self.emit(f"道具面板里没有{name}")
                self._dbg("no_item")
                return False
            self.click(*xy)
            self.last_action = "potion"
            if self._acted():
                return True
        return False

    def pp_potion(self) -> bool:
        return self._drink("活力药剂")

    def big_potion(self) -> bool:
        return self._drink("大血药")

    def escape(self) -> bool:
        ok, m = escape_flow(self.grab, self.click, lambda: self.ck("对战.逃跑.切换逃跑面板"), self.poll_map, self.emit)
        if m is not None:
            self._pending_map = m
        if ok:
            self.last_action = "escape"
        return ok

    def switch_to(self, color: str, dead: bool) -> bool:
        """换这个颜色的精灵上场。dead=True 是阵亡补位。"""
        for _ in range(3):
            if not switch_panel_open(self.grab()):
                self.ck("对战.切换精灵.切换精灵面板")
                t = now()
                while not switch_panel_open(self.grab()) and now() - t < 2:
                    time.sleep(0.05)
            a = self.grab()
            if not switch_panel_open(a):
                self.emit("切换面板没打开")
                self._dbg("switch_panel")
                continue
            icons = switch_icons(a)
            spots = [i for i, c in enumerate(icons) if c == color]
            if not spots:
                self.emit(f"切换面板里没有{color}：{icons}")
                return False
            t, tried = now(), 0
            last_click = -9.0
            self._turn_over = False
            while now() - t < 6:
                # 同色有好几只时，阵亡的那只头像颜色不变，所以没换上就轮到下一只
                if now() - last_click > 1.0 and switch_panel_open(self.grab()):
                    self.ck(f"对战.切换精灵.切换精灵{'一二三四五六'[spots[tried % len(spots)]]}")
                    self.ck("对战.切换精灵.出战")
                    tried, last_click = tried + 1, now()
                b = self.grab()
                self._turn_over = self._turn_over or not countdown(b)
                if own_color(b) == color and (not own_dead(b) or in_battle_panel(b)):
                    self._switched = not dead
                    self.emit(f"{'补位' if dead else '换上'}：{color}")
                    return True
                time.sleep(0.1)
            self.emit(f"点了出战 6 秒没换上，现在是{own_color(b)}")
            self._dbg("switch_out")
        return False

    # ---------------------------------------------------------------- 胶囊

    def _mouse_away(self) -> None:
        """鼠标停在格子上会弹说明框，盖住旁边几格。先挪开，等说明框消失。"""
        screen.game().mouse.hover_background(600, 300)
        time.sleep(0.2)

    def _stable_capsule_scan(self, timeout: float = 4.0) -> Optional[dict]:
        """面板停稳后连扫两次，一致才算。背景和空格都是蓝的，只看一帧会把「没加载完」当成「用完了」。"""
        t, prev, still, last = now(), None, 0, None
        while now() - t < timeout:
            a = self.grab()
            if not capsule_panel_open(a):
                prev, still = None, 0
                time.sleep(0.08)
                continue
            cur = a[550:690, 380:760]
            still = still + 1 if prev is not None and np.abs(cur - prev).mean() < 3 else 0
            prev = cur
            if still >= 2:
                got = scan_capsule_slots(a)
                if got and got == last:
                    return got
                last = got
            time.sleep(0.1)
        return None

    def capsule(self, order: List[str]) -> bool:
        """按顺序扔一个胶囊。用完的跳到下一种；扔不出去就逃跑，连续 3 场都这样置 out_of_capsules。"""
        if self.dry:
            self.emit("该扔胶囊，测试改逃跑")
            return self.escape()
        t, slots = now(), None
        for name in order:
            for _ in range(2):
                if now() - t > 12:
                    self.emit("这回合快到点了，下回合再扔")
                    return False
                if not self._open_panel("对战.捕捉.切换捕捉面板", capsule_panel_open):
                    self.emit("捕捉面板没打开")
                    self._dbg("capsule_panel")
                    return False
                if slots is None:
                    self._mouse_away()
                    slots = self._stable_capsule_scan()
                    if slots is None:
                        self.emit("捕捉面板一直没停稳")
                        self._dbg("capsule_unstable")
                        return False
                    if any(n in CAPSULE_ROW1 for n in order):
                        check_gacha_trigger(slots)
                    if order == DAR_CAPSULE_ORDER and not set(order) & set(slots):
                        self.emit("达尔用的超能、无敌胶囊都没有了，要补买")
                        self._dbg("dar_capsules_empty")
                if name not in slots:
                    self.emit(f"没有{name}胶囊")
                    break
                if not capsule_panel_open(self.grab()):     # 面板跳走了，点下去会点到技能一
                    continue
                self.click(*slots[name])
                self.last_action = "capsule"
                if self._acted():
                    WildFight.fail_streak = 0
                    self.used[name] += 1
                    self.emit(f"扔{name}胶囊")
                    return True
                self.emit(f"点了{name}胶囊没反应")
        WildFight.fail_streak += 1
        self._dbg("capsule_failed")
        self.out_of_capsules = WildFight.fail_streak >= 3
        self.emit(f"胶囊扔不出去，连续第 {WildFight.fail_streak} 场，逃跑")
        self.escape()
        return False

    def look_capsules(self) -> None:
        """开跑后第一场的第一回合看一眼还有哪几种胶囊。只有战斗里才有这个面板。"""
        if not self._open_panel("对战.捕捉.切换捕捉面板", capsule_panel_open):
            return
        self._mouse_away()
        slots = self._stable_capsule_scan(3.0)
        if slots is None:
            return
        WildFight.looked = True
        self.emit(f"胶囊还有：{'、'.join(slots) or '都没有了'}")
        check_gacha_trigger(slots)

    def capsule_order(self, plan: str) -> List[str]:
        """每场只定一次。"""
        if self._capsules is None:
            self._capsules = capsule_order_for(rare_species_now(), self.enemy, plan, self.home)
        return self._capsules

    # ---------------------------------------------------------------- 野外打法

    def run(self) -> Optional[int]:
        """进了野外战斗后调用，按敌方颜色自动打。返回打完回到的地图号；-1 回到地图但没有地图号；None 卡死或超时。"""
        ec, _ = enemy_color_stable(self.grab, 5.0)
        if ec is None:
            self.emit("认不出敌方颜色")
            self._dbg("enemy_unread")
        self.enemy = ec
        self.plan = plan = plan_for(ec, under_12h(), self.mode)
        self.emit(f"敌方{ec}，打法 {plan}")
        if recover_after(plan) or plan == "dar":
            self._start_film(f"{plan}_{ec}")
        st = {"plan": plan, "next": helpers(plan)}
        self.recover = recover_after(plan)

        def on_dead(a):
            down = own_color(a)
            if down and down not in self.recover:
                self.recover.append(down)
            while st["next"]:
                color = st["next"].pop(0)
                if color != down:           # 首发不是斯特尔时，倒下的可能就是下一只本身
                    if self.switch_to(color, dead=True):
                        return True
                    break
            self.emit("没有能补位的，逃跑")
            self.escape()
            return True

        def on_enemy(old, new):
            """尼尔家族会在战斗里变身，换成新颜色的打法。"""
            self.enemy, self._capsules = new, None
            self.plan = st["plan"] = plan_for(new, under_12h(), self.mode)
            self.emit(f"敌方从{old}变成{new}，打法 {st['plan']}")
            self._dbg(f"enemy_change_{new}")
            if recover_after(st["plan"]):
                st["next"] = helpers(st["plan"])
                self.recover += [c for c in recover_after(st["plan"]) if c not in self.recover]

        try:
            return self.battle_loop(ec, on_dead, lambda rnd: self._round(st["plan"], rnd), on_enemy)
        finally:
            self._film = None

    def _round(self, plan: str, rnd: int):
        """第 rnd 回合做什么。返回有没有生效。"""
        if plan == "escape":
            return self.escape()
        if rnd == 1 and not WildFight.looked:
            self.look_capsules()
        if plan in ("skill3", "skill4"):
            n = int(plan[-1])
            if self.pp is not None and self.pp.get(n, 0) >= PP_MAX[n]:
                self.emit(f"技能{NUMBER[n]}的 PP 用完了，逃跑去恢复")
                return self.escape()
            r = self.skill(n)
            if r is True and self.pp is not None:
                self.pp[n] = self.pp.get(n, 0) + 1
            return r
        if plan == "dar":
            return self.capsule(DAR_CAPSULE_ORDER)
        if plan == "nieo":
            return self.skill(1) if rnd == 1 else self.capsule(self.capsule_order(plan))
        # 稀有：前两回合斯特尔、吉米丽娅自爆，之后该隐控制和胶囊轮着来。会逃跑的一控一扔，不逃跑的一控两扔
        if rnd <= 2:
            return self.skill(1)
        cycle = 2 if plan == "flee_rare" else 3
        if (rnd - 3) % cycle == 0:
            self._controls += 1
            if self._controls % CTRL_PP == 0:
                self._potion_at = rnd + cycle - 1       # 下次控制之前补 PP
            return self.skill(1)
        if rnd == self._potion_at:
            return self.pp_potion()
        return self.capsule(self.capsule_order(plan))

    # ---------------------------------------------------------------- 底层循环

    def battle_loop(self, ec: Optional[str], on_dead: Callable, on_round: Callable, on_enemy: Callable = None,
                    max_s: float = 900.0, stuck_s: float = STUCK_S):
        """一直打到结束。ec 是敌方现在的颜色。三个钩子返回字符串都会马上结束，并把它原样返回。

        on_dead(a)       我方倒下。True 已补位；False 其实没倒，接着出手。
        on_round(rnd)    我方第 rnd 次出手。返回有没有生效，没生效且倒计时还在，同一回合重做一次。
        on_enemy(旧, 新)  敌方换了颜色。
        返回打完回到的地图号；-1 回到地图但没有地图号；None 卡死或超时（卡死时 stuck=True）。
        """
        t0, rnd, armed = now(), 0, True
        state, since = None, now()
        off_since = redone = None
        after_switch = False            # 换人以后面板一直在，看不到「离开轮到我」，改看倒计时重新出现
        self.stuck = self.saw_lose = self.caught = False
        while now() - t0 < max_s:
            check_stop("对战")
            m = self._pending_map if self._pending_map is not None else self.poll_map()
            if m is not None:
                self._pending_map = None
                self._finish(rnd, m)
                return m
            a = self.grab()
            box = dialog_1and1_open(a)
            fighting = battle_frame(a)
            if fighting and not box:
                self.saw_lose = own_dead(a) and enemy_hp(a) > 0.02
            if fighting or box or victory_open(a):
                off_since = None
            else:
                off_since = off_since or now()
                if now() - off_since > OFF_MAP_S:
                    self._dbg("end_no_map")
                    self._finish(rnd, -1)
                    return -1
            if countdown(a) != state:
                state, since = countdown(a), now()
                if state and after_switch:
                    armed, after_switch = True, False
            elif now() - since > stuck_s:
                self.emit(f"战斗卡死：倒计时{'一直在' if state else '一直没有'}，第 {rnd} 回合")
                self._dbg("stuck")
                self.stuck = True
                return None
            if box:
                self.click(*DIALOG_1AND1_CONFIRM)
                t = now()
                while now() - t < 0.6 and dialog_1and1_open(self.grab()):
                    time.sleep(0.03)
                armed = True
                continue
            if invite_open(a):
                self.click(*INVITE_CANCEL)
                time.sleep(0.3)
                continue
            down = own_dead(a) and dead_panel(a)
            my_turn = in_battle_panel(a) and (round_probe(a) or skill_panel_open(a))
            if not (my_turn or (down and countdown(a))) or victory_open(a):
                armed = True            # 离开过「轮到我」，下次再出现才是新回合
                time.sleep(0.03)
                continue
            if own_dead(a):
                r = on_dead(a)
                if isinstance(r, str):
                    return r
                if r:
                    armed = True        # 补位后倒计时不消失，直接在这回合出手
                    continue
            if not armed:
                time.sleep(0.05)
                continue
            new = enemy_color(a)
            if new and new != ec:
                r = on_enemy(ec, new) if on_enemy else None
                ec = new
                if isinstance(r, str):
                    return r
            rnd += 1
            armed = after_switch = self._switched = self._turn_over = False
            controls = self._controls
            ok = on_round(rnd)
            if isinstance(ok, str) and ok != "pp":
                return ok
            if not ok:
                b = self.grab()
                if countdown(b) and in_battle_panel(b) and redone != rnd:
                    self.emit(f"第 {rnd} 回合没点上，重做")
                    redone, self._controls = rnd, controls
                    rnd, armed = rnd - 1, True
                    continue
                self.emit(f"第 {rnd} 回合没出手")
            after_switch = self._switched
            if self._switched and self._turn_over:
                state, since = False, now()
                continue
            t = now()
            while now() - t < 4 and countdown(self.grab()) and self._pending_map is None:
                time.sleep(0.05)
        self.emit(f"打了 {max_s / 60:.0f} 分钟没结束")
        return None

    def _finish(self, rnd: int, m: int) -> None:
        self.caught = self.last_action == "capsule"
        self.outcome = {"capsule": "抓到了", "escape": "逃了"}.get(self.last_action, "输了" if self.saw_lose else "击败")
        self.emit(f"打完，{rnd} 回合，{self.outcome}，回到 {m} 图")

    # ---------------------------------------------------------------- 留底

    def _dbg(self, tag: str) -> None:
        screen.save(f"fight_{tag}")

    def _start_film(self, name: str) -> None:
        """稀有战斗每半秒存一张图，没抓到时好查原因。只留最近几场。"""
        root = os.path.join(screen.SHOT_DIR, instance(), "battles")
        self._film = os.path.join(root, time.strftime("%m%d_%H%M%S") + f"_{name}")
        os.makedirs(self._film, exist_ok=True)
        old = sorted((os.path.join(root, d) for d in os.listdir(root)), key=os.path.getmtime)[:-KEEP_FILMS]
        for d in old:
            shutil.rmtree(d, ignore_errors=True)

    def _save_frame(self, a) -> None:
        from PIL import Image

        Image.fromarray(a.astype("uint8")).save(os.path.join(self._film, f"{time.strftime('%H%M%S')}_{int(time.time() * 10) % 10}.jpg"))

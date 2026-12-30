"""野外模式主循环：尼奥 / 资源 / 稀有 / 探索 共用一套，新图只加数据（wild_maps）。

用法：lp = NewNieoLoop(); run_home(lp, 场数, 主图, rare=是不是稀有模式)

- 稀有模式守在主图，只点稀有，战后原地恢复，不去备用图。
- 其它模式没目标、没进成战斗或要恢复时，去备用图转一下再回来（备用图不打）。
- 任何异常都刷新重来，1 小时内超过 6 次才停下等人。
- 停止文件：每次截图都查，马上抛 Stopped。软停、到时长：两场之间或等刷新时停。
"""
import collections
import importlib
import json
import os
import subprocess
import time
import types

import numpy as np

from pilot.act import bag, login
from pilot.act import screen as S
from pilot.act.dialogs import dialog_guard, guard_paused
from pilot.base.capture import CaptureError
from pilot.base.stop import check_stop, instance, soft_stop_requested
from pilot.battle import wild_fight as WF
from pilot.modes import nieo_stats, qq_reader, wild_travel
from pilot.modes import wild_maps as W
from pilot.modes.engage import Engage, Got
from pilot.modes.spawn_scan import panel_cover, player_pos
from pilot.see import dialogs, maps
from pilot.see.battle_view import battle_frame, in_battle_panel, round_probe
from pilot.see.colors import enemy_color, own_color

PANEL_COVER = 0.10
BLOCKED_S = 120.0       # 被挡住或人点了不动，这么久就刷新。单纯没刷出怪不算
DIALOG_STUCK_N = 15     # 同一种框 30 秒内点了这么多次还在，就是点不掉
MAX_RESTARTS = 6
TIMER_GAP_S = 300.0     # 元神、孵化这一次刚试过，隔这么久才再为它刷新，免得一次接一次地刷
BOX_TEXT = (420, 285, 780, 400)
NORMAL = {"紫", "绿", "红", "墨绿", "棕"}
TEAM = ["斯特尔", "吉米丽娅", "该隐", "艾菲德斯"]
LEAD, FOLLOW = "斯特尔", "鱼龙王"


def optional(name):
    """定时和扭蛋由日常那边写，还没合进来时返回 None。"""
    try:
        return importlib.import_module(f"pilot.modes.{name}")
    except ModuleNotFoundError as e:
        if e.name != f"pilot.modes.{name}":
            raise
        return None


def box_text(a) -> str:
    """单按钮框里的字，读不到是空串。"""
    from PIL import Image

    x0, y0, x1, y1 = BOX_TEXT
    try:
        rows = qq_reader.ocr(Image.fromarray(a[y0:y1, x0:x1].astype("uint8")), "zh-Hans-CN")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:
        S.say(f"框里的字没读成：{e}")
        return ""
    return "".join(r["text"] for r in rows).replace(" ", "")


class NewNieoLoop:
    """box_text(画面) → 单按钮框里的字，用来认「当天已到上限」和「背包空」；不给就不认。

    hide_pets(编号集合)：开跑前只把这些精灵从地图上藏起来，别的放回来，返回要不要重开游戏；不给就不管。
    """

    def __init__(self, box_text=None, hide_pets=None, emit=None, pp_file=None):
        self.box_text, self.hide_pets = box_text, hide_pets
        self.say = emit or S.say
        self.click = S.click
        self.pp_file = pp_file or bag.pp_file()
        self.rare_only = False
        self.escape_only = False        # 探索：进战斗一律逃跑
        self.dry = False                # 该扔胶囊时改逃跑
        self.home = None
        self.fighter = None             # 换一种对战类，不写就是 WildFight
        self.what = None                # 记进对战记录的模式名
        self.boxes = collections.Counter()
        self.stats = collections.Counter(battles=0, caught=0, miss=0, switch=0, recover=0, restart=0)
        self.pp = self._load_pp()
        self.pending_recover = []       # 用过还没恢复的精灵颜色
        self.out_of_capsules = False
        self.last_load = None
        self.stuck_why = None
        self.frozen_walk = False
        self.daily_max = False
        self.until = 0.0                # 跑到什么时刻，0 是不限
        self._timer_tried = {}
        self.guard = types.SimpleNamespace(stuck="")        # 开跑后换成真的弹框守护
        self.new_reader()
        self._reset_watch()

    def _reset_watch(self):
        self._every = {}
        self._box_times = {}
        self._blocked_since = None

    # --- 时间和画面
    def now(self) -> float:
        """模式里的时间。"""
        return time.time() - S.held_s

    def grab(self):
        check_stop("野外模式")
        return S.grab()

    def every(self, key, gap_s) -> bool:
        """每 gap_s 秒最多一次返回 True。"""
        if self.now() - self._every.get(key, -gap_s) < gap_s:
            return False
        self._every[key] = self.now()
        return True

    def soft_stopped(self) -> bool:
        """该收尾了：有软停文件，或到了时长。"""
        return soft_stop_requested() or bool(self.until and time.time() > self.until)

    def new_reader(self) -> None:
        self.log = S.reader()

    def player(self, a, mid):
        return player_pos(a, (maps.load_map_attr().get(mid) or {}).get("人物光圈"))

    def look(self, mid):
        """截一帧，有框就先关掉。返回 (画面, 人物位置)。"""
        a = self.grab()
        if self.close_dialog(a):
            a = self.grab()
        return a, self.player(a, mid)

    def rebase(self):
        """基线：连拍 3 帧取中位数。"""
        frames = []
        for _ in range(3):
            frames.append(self.grab())
            time.sleep(0.04)
        return np.median(np.stack(frames), 0)

    # --- 框
    def close_dialog(self, a):
        """看到框就点掉，等它消失（最多 1.5 秒），返回框的种类，没有框返回 None。"""
        kind, xy = dialogs.classify(a)
        if not kind or not xy:
            return None
        self.click(*xy)
        t = self.now()
        while self.now() - t < 1.5:
            time.sleep(0.06)
            if dialogs.classify(self.grab())[0] != kind:
                break
        else:
            self.click(*xy)
        self.boxes[kind] += 1
        times = [t for t in self._box_times.get(kind, []) if self.now() - t < 30] + [self.now()]
        self._box_times = {kind: times}
        if len(times) >= DIALOG_STUCK_N:
            S.save("box_stuck")
            self.stuck_why = f"{kind}点不掉"
        return kind

    def clean_map(self, a) -> bool:
        return not (battle_frame(a) or dialogs.classify(a)[0])

    def wait_back_on_map(self, timeout=15.0) -> bool:
        t = self.now()
        while self.now() - t < timeout:
            a = self.grab()
            if self.clean_map(a):
                return True
            self.close_dialog(a)
            time.sleep(0.2)
        return False

    def lost(self):
        """要刷新重来的大问题：被踢回登录页，或守护点不掉框。没有返回 None。"""
        kind, self.guard.stuck = self.guard.stuck, ""
        if login.kicked():
            return "回到了登录页"
        return f"{kind}点不掉" if kind else None

    def blocked_check(self, a, mid) -> bool:
        """等刷新时每 5 秒看一次：被大面板或框挡着、人点了不动，连续满 2 分钟返回 True。"""
        if not self.every("被挡", 5):
            return False
        self.stuck_why = self.lost()
        if self.stuck_why:
            return True
        why = None
        if dialogs.loading_open(a) or in_battle_panel(a):
            pass
        elif panel_cover(a) >= PANEL_COVER:
            why = "大面板挡住"
        elif not self.clean_map(a):
            why = "框没关掉"
        elif self.frozen_walk:
            if self.every("再走一次", 40):
                self.walk_neutral(mid)
            why = "人点了不动" if self.frozen_walk else None
        if not why:
            self._blocked_since = None
            return False
        self._blocked_since = self._blocked_since or self.now()
        if self.now() - self._blocked_since < BLOCKED_S:
            return False
        S.save("blocked", a)
        self.stuck_why = why
        return True

    # --- 点谁
    def priority(self, mid) -> list:
        return W.rare_colors(mid) if self.rare_only else W.priority(mid)

    def is_rare(self, mid, color) -> bool:
        if self.rare_only or color in W.rare_colors(mid):
            return True
        return color not in NORMAL and self.priority(mid)[:1] == [color]

    def kill_rank(self, mid, color):
        """越小越先点：稀有 > 绿 > 红和紫按剩余 PP 比例轮换 > 其它。稀有模式照数据里的顺序。"""
        order = self.priority(mid)
        base = order.index(color) if color in order else 99
        if self.is_rare(mid, color):
            return 0, base
        if color == "绿":
            return 1, base
        if color in ("红", "墨绿", "紫"):
            left3 = 1 - self.pp[3] / WF.PP_MAX[3]
            left4 = 1 - self.pp[4] / WF.PP_MAX[4]
            return 2, 0 if (color != "紫") == (left3 >= left4) else 1
        return 3, base

    # --- 技能三、四自上次恢复以来用了几次
    def _load_pp(self) -> dict:
        try:
            with open(self.pp_file, encoding="utf-8") as f:
                return {3: 0, 4: 0, **{int(k): int(v) for k, v in json.load(f).items()}}
        except (OSError, ValueError):
            return {3: 0, 4: 0}

    def _save_pp(self) -> None:
        os.makedirs(os.path.dirname(self.pp_file), exist_ok=True)
        with open(self.pp_file, "w", encoding="utf-8") as f:
            json.dump(self.pp, f)

    # --- 切图、走路
    def switch(self, mid, to):
        """从 mid 走到 to，返回 (到了哪张图, 到的时刻)，失败 (None, None)。路上撞进战斗就打完再走。"""
        exits = W.exits(mid, to)
        self.new_reader()
        if not exits:
            steps = W.switch_steps(mid, to)
            if not steps or not all(wild_travel.do_step(s) or wild_travel.do_step(s) for s in steps):
                self.say(f"map{mid} 走不到 {to}")
                return None, None
            self.new_reader()
            self.stats["switch"] += 1
            return to, self.now()
        clicks = 0
        while clicks < 20:
            a = self.grab()
            if in_battle_panel(a):
                self.say("切图路上进了战斗")
                self.stats["battles"] += 1
                m, _ = self.fight()
                if m is None:
                    return None, None
                time.sleep(2.5)
                self.wait_back_on_map()
                continue
            if self.close_dialog(a):
                if self.stuck_why:
                    return None, None
                continue
            me = self.player(a, mid)
            near = min(exits, key=lambda p: (p[0] - me[0]) ** 2 + (p[1] - me[1]) ** 2) if me else exits[0]
            # 点了几次最近的都没反应，就轮着点
            self.click(*(near if clicks < 5 else exits[clicks % len(exits)]))
            clicks += 1
            t = self.now()
            while self.now() - t < 1.0:
                m = self.log.poll_map()
                if m is not None:
                    self.stats["switch"] += 1
                    self.say(f"切图 {mid}→{m}")
                    return m, self.now()
                time.sleep(0.05)
        self.say(f"map{mid} 点了 20 次出口都没切图")
        return None, None

    def walk_neutral(self, mid, abort=None) -> bool:
        return wild_travel.walk_neutral(self, mid, abort=abort)

    # --- 打
    def engage(self, t0, kind, mid) -> Got:
        self.stuck_why = None
        return Engage(self, t0, kind, mid).run()

    def fight(self):
        """打一场，返回 (战后地图号, 回到地图的时刻)。没打完返回 (None, None)。"""
        self._reset_watch()
        self.frozen_walk = False
        self.log.time = 0.0
        if self.escape_only:
            return self.fight_escape()
        fighter = self.fighter or WF.WildFight
        f = fighter(self.grab, poll_map=self.log.poll_map, emit=self.say, pp=self.pp, home=self.home,
                    mode="rare" if self.rare_only else None, dry=self.dry)
        m = f.run()
        if m == -1:             # 回到了地图，但日志没给地图号
            m = S.last_map()
        self._save_pp()
        self._record(f)
        self.pending_recover += [c for c in f.recover if c not in self.pending_recover]
        worn = any(self.pp[k] >= WF.PP_MAX[k] for k in (3, 4))
        if worn and WF.OURS[LEAD] not in self.pending_recover:
            self.pending_recover.append(WF.OURS[LEAD])
        self.out_of_capsules = f.out_of_capsules
        self.stats["caught"] += bool(f.caught)
        if m is None:
            self.stuck_why = "战斗卡死" if f.stuck else "战斗太久没结束"
        return m, self._map_time()

    def _record(self, f) -> None:
        nieo_stats.record(self.what or ("rare" if self.rare_only else "nieo"), self.home, f)

    def fight_escape(self):
        t = self.now()
        while self.now() - t < 120:
            m = self.log.poll_map()
            a = self.grab()
            if m is None and in_battle_panel(a) and round_probe(a):
                color = enemy_color(a)
                _, m = WF.escape_flow(self.grab, WF.ui_click, lambda: S.ck("对战.逃跑.切换逃跑面板"), self.log.poll_map, self.say)
                m = m or self.log.wait_map(timeout_s=10)
                self._record(types.SimpleNamespace(enemy=color, plan="escape", outcome="逃了" if m else "", used={}))
            if m is not None:
                return m, self._map_time()
            time.sleep(0.1)
        self.stuck_why = "120 秒没逃出战斗"
        return None, None

    def _map_time(self) -> float:
        """刷新从地图号出现那一刻起算，不是从对战代码返回起算。"""
        t = self.log.time
        return t - S.held_s if t and time.time() - t < 30 else self.now()

    # --- 恢复、刷新
    def in_fight(self, may_restart: bool) -> bool:
        """开局时人在战斗里就不动它，可能是用户在打。may_restart：窗口没了也行，反正要刷新登录。"""
        try:
            a = self.grab()
        except CaptureError:
            if may_restart:
                return False
            raise
        # 标题页右下也是蓝的，要读得出头像颜色才算真在战斗里
        if in_battle_panel(a) and (own_color(a) or enemy_color(a)):
            self.say("开局时在战斗里，不动")
            return True
        return False

    def bag_recover(self, colors) -> bool:
        """开一次背包，恢复这些颜色的精灵，关背包。"""
        names = [n for n, c in WF.OURS.items() if c in colors]
        with guard_paused():        # 恢复要自己看提示框
            if not bag.prep_pets(heal=names):
                return False
        self._recovered(colors)
        return True

    def _recovered(self, colors) -> None:
        if WF.OURS[LEAD] in colors:
            self.pp.update({3: 0, 4: 0})
            self._save_pp()
        self.pending_recover = [c for c in self.pending_recover if c not in colors]

    def full_restart(self, home) -> bool:
        """刷新登录 → 核对背包一、恢复、首发、跟随 → 到点的元神、孵化 → 走回主图。"""
        try:
            self.grab()
        except CaptureError:
            pass                # 游戏窗口没了，只能重开
        main = instance() == "main"
        timers = optional("timers") if main else None
        with guard_paused():        # 登录、背包、回基地都自己处理框
            if not login.reconnect(lead=LEAD, follow=FOLLOW, heal=TEAM, tries=3, after_follow=timers and timers.run_if_due):
                return False
        if main:
            self._recovered(list(WF.OURS.values()))
        self._reset_watch()
        self.guard.stuck = ""
        self.stuck_why, self.frozen_walk = None, False
        ok = wild_travel.goto_home(home)
        self.new_reader()
        return ok

    # --- 到点要去做的别的事
    def timers_due(self) -> list:
        """到点的元神、孵化。刷新重来时顺带做。没做成就接着再试，连着失败几次由 timers 自己停。"""
        timers = optional("timers")
        return [] if timers is None else [k for k in timers.trigger_now() if time.time() - self._timer_tried.get(k, 0) > TIMER_GAP_S]

    def mark_timers(self) -> None:
        self._timer_tried.update({k: time.time() for k in self.timers_due()})

    def gacha_due(self) -> bool:
        return instance() == "main" and os.path.exists(WF.GACHA_FLAG) and optional("gacha") is not None


class LoadLag:
    """入战加载越来越慢说明游戏卡了。最近 10 场的中位数比本次登录的基线慢 0.25 秒，或超过 4.5 秒，就该刷新。"""

    WINDOW, MARGIN_S, MAX_S = 10, 0.25, 4.5

    def __init__(self):
        self.loads = []

    def slow(self, load_s) -> bool:
        if load_s is None:
            return False
        self.loads.append(load_s)
        if len(self.loads) < self.WINDOW:
            return False
        med = float(np.median(self.loads[-self.WINDOW:]))
        first = self.loads[1:self.WINDOW + 1]       # 第 1 场是冷启动，不算
        base = float(np.median(first)) if len(first) == self.WINDOW else None
        return med >= self.MAX_S or (base is not None and med >= base + self.MARGIN_S)


class _HomeRun:
    def __init__(self, lp, n_battles, home, prepare, final_recover, catch_n):
        self.lp, self.n, self.home = lp, n_battles, home
        self.prepare, self.final_recover, self.catch_n = prepare, final_recover, catch_n
        self.side = W.backup(home)
        self.battles0, self.caught0 = lp.stats["battles"], lp.stats["caught"]
        self.mid, self.t0, self.kind = None, None, "切图"
        self.trouble = None
        self.misses = 0
        self.restarts = []
        self.lag = LoadLag()

    def finished(self) -> bool:
        st = self.lp.stats
        return st["battles"] - self.battles0 >= self.n or bool(self.catch_n and st["caught"] - self.caught0 >= self.catch_n)

    # --- 开局
    def start(self) -> bool:
        lp = self.lp
        if lp.in_fight(self.prepare):
            return False
        hide = W.hide_ids(self.home) if lp.rare_only else set()
        if lp.hide_pets:
            try:                    # 空的也要调：把上个模式藏起来的放回去
                if lp.hide_pets(hide) and not self.prepare:
                    self.trouble = "藏起或放回普通精灵后要重开游戏"
                    return True
            except OSError as e:
                lp.say(f"藏普通精灵没成，照样跑：{e}")
        if self.prepare:
            lp.mark_timers()
            if lp.full_restart(self.home):
                self.mid, self.t0 = self.home, lp.now()
            else:
                self.trouble = "开局没准备好"
            return True
        if S.last_map() not in (self.home, self.side):
            wild_travel.goto_home(self.home)
            lp.new_reader()
        self.mid = S.last_map()
        if self.mid not in (self.home, self.side) or not lp.wait_back_on_map(8):
            self.trouble = "开局没到干净的主图"
        self.stay() if self.mid == self.home else self.go(self.home)
        return True

    # --- 换位置
    def stay(self) -> None:
        """留在原地，重拍基线接着等。"""
        self.t0, self.kind = self.lp.now() - 1.6, "切图"

    def go(self, to) -> None:
        self.mid, self.t0 = self.lp.switch(self.mid, to)
        self.kind = "切图"

    def hop_side_and_back(self) -> None:
        """去备用图转一下就回来，不在那边打。"""
        self.go(self.side)
        if self.mid is not None:
            time.sleep(1.0)
            self.lp.wait_back_on_map()
            self.go(self.home)

    # --- 主循环
    def run(self) -> dict:
        lp = self.lp
        if self.start():
            while not (self.finished() or lp.soft_stopped()):
                self.trouble = self.trouble or self.between()
                if self.trouble:
                    if not self.restart():
                        break
                    continue
                if not self.one_round():
                    break
            time.sleep(2.5)
            lp.wait_back_on_map(20)
        lp.say(f"结束 {dict(lp.stats)}")
        return dict(lp.stats)

    def between(self):
        """两场之间要做的别的事。返回要刷新重来的原因，没有返回 None。"""
        lp = self.lp
        lost = lp.lost()
        if lost:
            return lost
        if self.mid not in (None, self.home):
            self.go(self.home)
        if self.mid != self.home:
            return lp.stuck_why or "切图失败"
        if lp.timers_due():
            return "孵化/元神到点"
        if lp.gacha_due():
            lp.say("胶囊用完的标记在 → 放生、买牌、扭蛋")
            with guard_paused():
                optional("gacha").release_buy_gacha()
            return "扭蛋做完，回主图"
        if lp.rare_only and W.rare_window(self.home):
            return self.wait_window()
        return None

    def wait_window(self):
        """稀有只在每小时前几分钟刷：过了就等到整点，再进出一次。"""
        lp, minutes = self.lp, W.rare_window(self.home)

        def closed():
            return int(time.time() // 60) % 60 >= minutes

        if not closed():
            return None
        lp.say(f"map{self.home} 每小时只刷前 {minutes} 分钟，等到整点")
        while closed():
            if lp.soft_stopped():
                return None
            lost = "孵化/元神到点" if lp.timers_due() else lp.lost()
            if lost:
                return lost
            lp.grab()
            time.sleep(5)
        self.hop_side_and_back()
        return None if self.mid else "切图失败"

    def restart(self) -> bool:
        """刷新重来。1 小时内出问题太多次返回 False。"""
        lp, now = self.lp, time.time()
        if self.trouble != "孵化/元神到点":
            self.restarts = [t for t in self.restarts if now - t < 3600] + [now]
        if len(self.restarts) > MAX_RESTARTS:
            lp.say(f"1 小时内刷新了 {MAX_RESTARTS} 次还在出问题（{self.trouble}），停下等人看")
            return False
        lp.say(f"{self.trouble} → 刷新重来")
        lp.mark_timers()
        lp.stats["restart"] += 1
        if not lp.full_restart(self.home):
            self.trouble = "刷新重来失败"
            return True
        self.trouble, self.misses, self.lag = None, 0, LoadLag()
        self.mid, self.t0, self.kind = self.home, lp.now(), "切图"
        return True

    def one_round(self) -> bool:
        """找一只打一场。返回 False = 整个模式结束。"""
        lp = self.lp
        if lp.soft_stopped():     # 等整点时可能到时长了
            return False
        got = lp.engage(self.t0, self.kind, self.mid)
        if got is Got.BATTLE:
            self.misses = 0
            return self.battle()
        if got is Got.STOP:
            return False
        if got is Got.DAILY_MAX:
            lp.daily_max = True
            lp.wait_back_on_map()
            return False
        if got is Got.STUCK:
            self.trouble = lp.stuck_why
        elif got is Got.NO_TARGET:
            self.hop_side_and_back() if W.rare_visit(self.home) else self.stay()
        elif got in (Got.LATE, Got.EDGE_ONLY):
            self.stay() if lp.rare_only else self.hop_side_and_back()
        elif got is Got.MISS:
            self.missed()
        return True

    def missed(self) -> None:
        lp = self.lp
        lp.stats["miss"] += 1
        self.misses += 1
        if self.misses >= 3:
            self.trouble = "连续 3 次进不了战斗"
        elif not lp.wait_back_on_map():
            self.trouble = "15 秒没回到干净地图"
        elif lp.rare_only and not W.rare_visit(self.home):
            self.stay()         # 切走稀有就没了
        else:
            self.hop_side_and_back()

    def battle(self) -> bool:
        lp = self.lp
        lp.stats["battles"] += 1
        slow = self.lag.slow(lp.last_load)
        lp.last_load = None
        self.mid, self.t0 = lp.fight()
        self.kind = "逃跑"
        if lp.out_of_capsules:
            lp.say("胶囊用完，停下等补货")
            return False
        if self.mid is None:
            self.trouble = lp.stuck_why
            return True
        if self.finished() and not self.final_recover:
            return True         # 恢复留给调用方下一次开背包
        if lp.pending_recover:
            self.recover()
        elif self.mid != self.home:
            self.settle() and self.go(self.home)
        if slow and not self.trouble:
            self.trouble = "入战加载变慢"
        return True

    def settle(self) -> bool:
        time.sleep(2.5)
        if self.lp.wait_back_on_map():
            return True
        self.trouble = "战后 15 秒没回到干净地图"
        return False

    def recover(self) -> None:
        """稀有模式原地恢复；其它模式去备用图恢复再回来。"""
        lp = self.lp
        if not self.settle():
            return
        if not lp.rare_only and self.mid == self.home:
            self.go(self.side)
            if self.mid is None:
                return
            time.sleep(1.5)
            lp.wait_back_on_map()
        colors = list(lp.pending_recover)
        lp.say(f"map{self.mid} 战后恢复 {colors}")
        if not (lp.bag_recover(colors) or lp.bag_recover(colors)):
            self.trouble = "战后恢复没成功"     # 不带残血进下一场
            return
        lp.stats["recover"] += 1
        self.stay() if self.mid == self.home else self.go(self.home)


def run_home(lp: NewNieoLoop, n_battles=9999, home=10, rare=False, prepare=True, max_s=0.0, final_recover=True, catch_n=0) -> dict:
    """守在 home 打，返回统计。

    rare           稀有模式
    prepare        开局刷新登录，核对背包一、恢复、首发、跟随；False 是刚准备过，直接去主图
    max_s          跑多久，0 是不限
    final_recover  False = 最后一场打完不恢复，留给调用方
    catch_n        抓到几只就结束，0 是不限
    当天已到上限时 lp.daily_max 是 True。
    """
    lp.rare_only, lp.daily_max, lp.home = rare, False, home
    lp.until = time.time() + max_s if max_s else 0.0
    with dialog_guard() as lp.guard:
        got = _HomeRun(lp, n_battles, home, prepare, final_recover, catch_n).run()
    text = "" if rare else nieo_stats.report()
    if text:
        lp.say("今晚尼奥统计\n" + text)
    return got

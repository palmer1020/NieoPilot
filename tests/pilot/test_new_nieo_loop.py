"""野外模式：不开游戏，用假画面、假时间、假动作测。"""
import contextlib
import types

import numpy as np
import pytest

from pilot.modes import wild_maps as W
from pilot.see.colors import PAL

from pilot.act import bag, login, screen, walk
from pilot.base import accounts, stop
from pilot.battle import wild_fight as WF
from pilot.modes import engage as E
from pilot.modes import spawn_scan, wild_travel
from pilot.modes import new_nieo_loop as N
from pilot.see import dialogs, maps

# 定时和扭蛋由日常那边写，这里只用假的，不放进 sys.modules，免得漏到别的测试
timers, gacha = types.SimpleNamespace(), types.SimpleNamespace()

STAND = {10: [(540, 480)], 11: [(720, 410)], 320: [(690, 575)]}


class World:
    """假游戏：时间只靠截图和 sleep 往前走。"""

    def __init__(self):
        self.t = 1_000_000.0
        self.map, self.loaded = 10, self.t
        self.me = [540, 450]
        self.spawns = {}            # {(图, 点号): 颜色}，每次进图 4.85 秒后刷出来
        self.battle = None          # 进战斗的时刻
        self.goto = None            # (到达时刻, 要进战斗的点)
        self.clicks, self.did, self.maps, self.fights = [], [], [], []
        self.box = None             # (种类, 点哪)
        self.hold_at = None
        self.held = False
        self.outcomes = []
        self.now_due = []
        self.kicked = False
        self.enter = True
        self.login_map = 102        # 刷新登录后人在哪
        self.frame = self.frame_key = None

    # 时间
    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s

    # 画面
    def grab(self):
        self.t += 0.2
        if self.hold_at and self.t >= self.hold_at:
            self.held, self.hold_at = True, None
            before = len(self.clicks)
            self.t += 1000
            screen.held_s += 1000
            assert len(self.clicks) == before
        if self.goto and self.t >= self.goto and self.battle is None:
            self.battle, self.goto = self.t, None
        key = (self.map, tuple(self.me), tuple(sorted(self.spawns.items())), self.battle and self.t - self.battle > 2, self.spawned())
        if key != self.frame_key:
            self.frame, self.frame_key = self.draw(), key
        return self.frame

    def spawned(self):
        return self.t - self.loaded >= 4.85

    def draw(self):
        if self.battle is not None:
            a = np.zeros((700, 1200, 3), np.int32)
            if self.t - self.battle > 2:
                a[0, 0] = 1
            return a
        a = np.full((700, 1200, 3), 160, np.int32)
        for (m, n), c in self.spawns.items():
            if m == self.map and self.spawned():
                p = W.spawn_points(m)[n]
                x0, y0, x1, y1 = p["scan"][0]
                if W.wander(m):
                    x0, y0 = (x0 + x1) // 2, (y0 + y1) // 2
                a[y0:y0 + 6, x0:x0 + 6] = PAL[c]
        x, y = self.me
        a[y + 20:y + 30, x - 30:x + 30] = (0, 255, 0)
        return a

    # 动作
    def click(self, x, y):
        assert self.battle is None, "过场或战斗里点了地图"
        self.clicks.append((x, y))
        if self.box and (x, y) == self.box[1]:
            self.box = None
            return
        for m, to in ((10, 11), (11, 10), (320, 35), (35, 320)):
            if self.map == m and (x, y) in W.exits(m, to):
                self.set_map(to)
                return
        hit = [n for (m, n) in self.spawns if m == self.map and abs(W.spawn_points(m)[n]["click"][0] - x) < 60
               and abs(W.spawn_points(m)[n]["click"][1] - y) < 60]
        if hit and self.enter and not self.goto:
            self.goto = self.t + 1

    def set_map(self, m):
        self.map, self.loaded = m, self.t
        self.maps.append(m)
        x, y = STAND.get(m, [(600, 400)])[0]
        self.me = [x, y - 30]

    def xxabb(self, b, a, rounds=None, gap=0.1, done=None, **kw):
        for p in (a, b, b):
            if done():
                return True
            self.clicks.append(p)
        self.me = [b[0], b[1] - 30]
        self.t += 0.3
        return False


class FakeReader:
    def __init__(self, w):
        self.w, self.i, self.time = w, len(w.maps), 0.0

    def wait_map(self, mid=None, timeout_s=8):
        return self.poll_map()

    def poll_map(self):
        new, self.i = self.w.maps[self.i:], len(self.w.maps)
        if new:
            self.time = self.w.t
        return new[-1] if new else None


@pytest.fixture
def w(monkeypatch, tmp_path):
    w = World()

    def put(obj, **names):
        for k, v in names.items():
            monkeypatch.setattr(obj, k, v, raising=False)

    class FakeFight:
        def __init__(self, grab, poll_map, emit, pp, home, mode, dry):
            self.poll_map, self.pp, self.mode = poll_map, pp, mode
            self.recover, self.caught, self.stuck, self.out_of_capsules = [], False, False, False
            self.enemy, self.plan, self.outcome, self.used = "紫", "skill4", "击败", {}

        def run(self):
            for k, v in (w.outcomes.pop(0) if w.outcomes else {}).items():
                self.pp.update(v) if k == "pp" else setattr(self, k, v)
            w.fights.append((w.map, self.mode, w.clicks[-1]))
            w.t += 10
            w.battle = None
            w.set_map(w.map)
            return self.poll_map()

    for m in (E, N, wild_travel):
        put(m, time=w, in_battle_panel=lambda a: a[0, 0, 0] == 1)
    put(E, round_probe=lambda a: True)
    put(screen, held_s=0.0, grab=w.grab, click=w.click, ck=lambda k: None, say=lambda *a: None, save=lambda *a: "",
        last_map=lambda: w.map, reader=lambda: FakeReader(w))
    put(walk, xxabb=w.xxabb, goto_planet=lambda k, to: w.did.append(("传送", to)) or w.set_map(to) or True, map_ready=lambda: True)
    put(dialogs, classify=lambda a: w.box if w.box and w.battle is None else (None, None))
    put(maps, load_stand_ok=lambda: STAND, load_map_attr=lambda: {})
    put(bag, prep_pets=lambda heal=(), lead=None: w.did.append(("恢复", w.map, tuple(heal))) or True)

    def reconnect(**kw):
        w.did.append(("刷新",))
        w.battle = w.goto = w.box = None
        w.kicked = False
        w.set_map(w.login_map)
        if kw.get("after_follow"):
            kw["after_follow"]()
        return True

    put(login, reconnect=reconnect, kicked=lambda: w.kicked)
    w.guard = types.SimpleNamespace(stuck="")
    put(N, dialog_guard=lambda: contextlib.nullcontext(w.guard))
    put(N, optional={"timers": timers, "gacha": gacha}.get)
    put(timers, trigger_now=lambda: list(w.now_due), run_if_due=lambda: w.now_due and w.did.append(("计时",)))
    put(gacha, release_buy_gacha=lambda: w.did.append(("扭蛋",)))
    put(WF, WildFight=FakeFight, PP_MAX={3: 5, 4: 30}, GACHA_FLAG=str(tmp_path / "flag"),
        OURS={"斯特尔": "橄榄", "吉米丽娅": "粉", "该隐": "亮紫", "艾菲德斯": "红"})
    monkeypatch.setattr(accounts, "LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(stop, "ROOT", str(tmp_path))
    monkeypatch.setenv("NIEO_INSTANCE", "main")
    w.tmp = tmp_path
    return w


def loop(w, **kw):
    return N.NewNieoLoop(pp_file=str(w.tmp / "pp" / "pp.json"), emit=lambda *a: None, **kw)


def run(w, n=1, home=10, lp=None, **kw):
    kw.setdefault("prepare", False)
    return N.run_home(lp or loop(w), n, home, **kw)


def picked(w):
    """每场是点了哪个刷新点进去的。"""
    return [next(n for n, p in W.spawn_points(m).items() if p["click"] == xy) for m, _, xy in w.fights]


# --- 点谁

def test_rare_first_even_if_far_on_edge(w):
    edge = min(W.rare_only_points(10))
    w.spawns = {(10, 3): "紫", (10, edge): "橄榄"}
    run(w)
    assert picked(w) == [edge]


def test_nearest_of_same_rank(w):
    w.spawns = {(10, n): "紫" for n in (2, 3, 4, 5, 6, 7)}
    run(w)
    far = {n: (abs(p["click"][0] - 540), abs(p["click"][1] - 450)) for n, p in W.spawn_points(10).items() if n in range(2, 8)}
    seen = [n for n, d in far.items() if max(d) >= 60]      # 人物压着的点看不清，不算
    assert picked(w) == [min(seen, key=lambda n: sum(far[n]))]


def test_priority_order(w):
    lp = loop(w)
    rank = lambda c, mid=55: lp.kill_rank(mid, c)
    assert rank("橙") < rank("绿") < rank("红") < rank("紫")
    lp.pp[3] = 1            # 打过 1 只红，先打紫
    assert rank("紫") < rank("红")
    lp.pp[4] = 6            # 6 只紫之后又轮到红
    assert rank("红") <= rank("紫")
    assert rank("橙", 11) > rank("紫", 11)     # 小豆芽最低


def test_edge_points_only_for_rare(w):
    w.spawns = {(10, n): "紫" for n in W.rare_only_points(10)}
    run(w, max_s=60)
    assert not w.fights
    assert 11 in w.maps and w.map == 10       # 去备用图转一下又回来
    assert ("刷新",) not in w.did              # 没目标不算出问题


def test_edge_point_large_form_is_not_rare(w):
    """105 的墨绿排第一，但只是普通大形态。"""
    assert not loop(w).is_rare(105, "墨绿")


# --- 备用图

def test_backup_map_when_battle_never_starts(w):
    w.spawns, w.enter = {(10, 3): "紫"}, False
    st = run(w, max_s=40)
    assert st["miss"] >= 1 and w.maps[:2] == [11, 10]


def test_three_misses_refresh(w):
    w.spawns, w.enter = {(10, 3): "紫"}, False
    run(w, max_s=120)
    assert ("刷新",) in w.did


def test_resource_heals_on_backup_map(w):
    w.spawns = {(10, 3): "紫"}
    w.outcomes = [{"recover": ["橄榄", "红"], "caught": True}]
    run(w, n=2)
    assert w.did == [("恢复", 11, ("斯特尔", "艾菲德斯"))]
    assert w.fights[1][0] == 10


def test_rare_heals_in_place_and_never_leaves(w):
    w.set_map(320)
    w.login_map = 320
    w.spawns = {(320, 4): "蓝绿"}
    w.outcomes = [{"recover": ["橄榄", "粉", "亮紫"], "caught": True}]
    run(w, n=2, home=320, rare=True)
    assert w.did == [("恢复", 320, ("斯特尔", "吉米丽娅", "该隐"))]
    assert set(w.maps) == {320}
    assert w.fights[0][1] == "rare"


def test_rare_waits_in_place(w):
    w.set_map(320)
    w.login_map = 320
    st = run(w, home=320, rare=True, max_s=300)
    assert set(w.maps) == {320} and st["restart"] == 0


def test_rare_ignores_normal(w):
    w.spawns = {(10, 3): "紫"}
    run(w, rare=True, max_s=100)
    assert not w.fights


# --- 恢复条件

def test_no_heal_after_normal_fight(w):
    """满 12 小时后普通精灵由对战逻辑直接逃跑：不用技能，也就不用恢复。"""
    w.spawns = {(10, 3): "紫"}
    run(w, n=3)
    assert len(w.fights) == 3 and not w.did


def test_heal_when_pp_used_up_then_counter_resets(w):
    w.spawns = {(10, 3): "紫"}
    w.outcomes = [{"pp": {4: 30}}]
    lp = loop(w)
    run(w, n=2, lp=lp)
    assert w.did == [("恢复", 11, ("斯特尔",))]
    assert lp.pp == loop(w).pp == {3: 0, 4: 0}


def test_caller_can_keep_last_heal(w):
    w.set_map(320)
    w.login_map = 320
    w.spawns = {(320, 4): "蓝绿"}
    w.outcomes = [{"recover": ["橄榄"]}, {"recover": ["橄榄"], "caught": True}]
    lp = loop(w)
    st = run(w, n=99, home=320, rare=True, final_recover=False, catch_n=1, lp=lp)
    assert st["battles"] == 2 and st["caught"] == 1
    assert len(w.did) == 1 and lp.pending_recover == ["橄榄"]


# --- 去主图

def test_already_there_no_teleport(w):
    assert wild_travel.goto_home(10)
    assert not w.did and not w.clicks


def test_goto_home_continues_mid_route(w):
    assert wild_travel.goto_home(11)
    assert not w.did and w.map == 11
    w.map = 102
    assert wild_travel.goto_home(11)
    assert w.did == [("传送", 10)] and w.map == 11


# --- 停、卡住

def test_stop_file_stops_at_once(w):
    lp = loop(w)
    old, start = w.grab, w.t

    def grab():
        if w.t > start + 30:
            (w.tmp / "STOP_NIEO").touch()
        return old()

    screen.grab = grab
    with pytest.raises(stop.Stopped):
        run(w, lp=lp)
    assert w.t < start + 35


def test_soft_stop_while_waiting(w):
    (w.tmp / "SOFT_STOP_main").touch()
    run(w)
    assert not w.fights and not w.did


def test_play_bonus_waits_for_person(w):
    w.spawns = {(10, 3): "紫"}
    w.hold_at = w.t + 6
    run(w)
    assert w.held and len(w.fights) == 1 and not w.did


def test_blocked_two_minutes_refreshes(w, monkeypatch):
    w.set_map(320)
    w.login_map = 320
    monkeypatch.setattr(N, "panel_cover", lambda a: 0.3)
    st = run(w, home=320, rare=True, max_s=150)
    assert st["restart"] == 1


def test_box_that_wont_close_refreshes(w, monkeypatch):
    monkeypatch.setattr(dialogs, "classify", lambda a: ("1and1", (1, 1)) if ("刷新",) not in w.did else (None, None), raising=False)
    st = run(w, max_s=100)
    assert st["restart"] == 1


def test_person_panel_means_arrived(w):
    lp = loop(w)
    w.me = [100, 300]

    def xxabb(b, a, done=None, **kw):
        done()
        w.box = ("人物面板", (900, 100))

    walk.xxabb = xxabb
    assert lp.walk_neutral(10)
    assert w.clicks == [(900, 100)]


def test_daily_max_needs_two_boxes_saying_so(w, monkeypatch):
    w.set_map(320)
    w.login_map = 320
    w.spawns, w.enter = {(320, 4): "蓝绿"}, False
    old = w.click

    def click(x, y):
        old(x, y)
        if (x, y) != (5, 5):
            w.box = ("1and1", (5, 5))

    monkeypatch.setattr(screen, "click", click)
    lp = loop(w, box_text=lambda a: "次数达到了最大值")
    run(w, home=320, rare=True, lp=lp, max_s=60)
    assert lp.daily_max


# --- 到点的别的事

def test_timer_restarts_once(w):
    w.set_map(320)
    w.login_map = 320
    w.now_due = ["元神"]
    st = run(w, home=320, rare=True, max_s=100)
    assert st["restart"] == 1 and w.did.count(("计时",)) == 1


def test_gacha_flag_between_fights(w, monkeypatch):
    flag = w.tmp / "flag"
    flag.touch()
    monkeypatch.setattr(gacha, "release_buy_gacha", lambda: w.did.append(("扭蛋",)) or flag.unlink(), raising=False)
    w.spawns = {(10, 3): "紫"}
    run(w)
    assert w.did[:2] == [("扭蛋",), ("刷新",)] and len(w.fights) == 1


def test_give_up_after_six_restarts(w, monkeypatch):
    login.reconnect = lambda **kw: w.did.append(("刷新",)) or False
    w.map = None
    walk.goto_planet = lambda k, to: False
    monkeypatch.setattr(walk, "goto_other_galaxy", lambda *a: False)     # 直接赋值会留到后面的测试里
    run(w)
    assert w.did.count(("刷新",)) == N.MAX_RESTARTS


def test_wait_hour_window(w):
    """108 每小时只刷前 10 分钟：过了就等到整点再进出一次。"""
    w.t = 3600 * 1000 + 50 * 60
    w.map = 108
    hops = []
    lp = loop(w)
    lp.switch = lambda mid, to: hops.append(to) or (w.set_map(to) or to, w.t)
    run(w, home=108, rare=True, lp=lp, max_s=11 * 60)
    assert hops[:2] == [102, 108]
    assert w.t >= 3600 * 1001


def test_lag():
    lag = N.LoadLag()
    assert not any(lag.slow(2.0) for _ in range(12))
    assert any(lag.slow(2.4) for _ in range(6))
    assert not lag.slow(None)


# --- 认画面

# --- 认画面

def test_small_ring_uses_map_attr():
    a = np.full((700, 1200, 3), 100)
    a[400:410, 300:325] = (20, 170, 20)
    assert spawn_scan.player_pos(a) is None
    x, y = spawn_scan.player_pos(a, {"宽": [18, 60]})
    assert abs(x - 312) < 1 and abs(y - 379.5) < 1
    assert spawn_scan.player_pos(a, {"宽": [18, 60], "排除": [[290, 390, 330, 420]]}) is None


# --- 开局

def test_mode_starts_with_one_login(w):
    w.login_map = 102
    w.now_due = ["元神"]
    w.spawns = {(10, 3): "紫"}
    run(w, prepare=True)
    assert w.did.count(("刷新",)) == 1 and w.did[:2] == [("刷新",), ("计时",)]
    assert not [d for d in w.did if d[0] == "恢复"]       # 恢复在刷新登录里一起做，不再开第二次背包
    assert len(w.fights) == 1


def test_start_leaves_a_fight_alone(w, monkeypatch):
    w.battle = w.t - 10
    monkeypatch.setattr(N, "own_color", lambda a: "橄榄")
    run(w, prepare=True)
    assert not w.did and not w.fights


# --- 大问题：掉线、框点不掉

def test_kicked_to_login_page_restarts(w):
    w.spawns = {(10, 3): "紫"}
    w.kicked = True
    assert run(w)["restart"] == 1 and len(w.fights) == 1


def test_kicked_while_waiting_for_rare(w, monkeypatch):
    w.map = w.login_map = 320
    lp, base = loop(w), N.NewNieoLoop.rebase
    real, seen = N._HomeRun.restart, []

    def rebase(self):
        w.kicked = not seen         # 拍完基线、开始等的时候掉线
        return base(self)

    def restart(self):
        seen.append(self.trouble)
        w.spawns = {(320, 4): "蓝绿"}
        return real(self)

    monkeypatch.setattr(N.NewNieoLoop, "rebase", rebase)
    monkeypatch.setattr(N._HomeRun, "restart", restart)
    run(w, 1, 320, lp=lp, rare=True)
    assert seen == ["回到了登录页"] and len(w.fights) == 1


def test_box_the_guard_cannot_close(w):
    w.spawns = {(10, 3): "紫"}
    w.guard.stuck = "1and1"
    assert run(w)["restart"] == 1 and not w.guard.stuck


def test_failed_timer_is_retried_but_not_back_to_back(w):
    lp = loop(w)
    w.now_due = ["孵化"]
    assert lp.timers_due() == ["孵化"]
    lp.mark_timers()
    assert not lp.timers_due()
    w.t += N.TIMER_GAP_S + 1
    assert lp.timers_due() == ["孵化"]


def test_hide_pets_needs_a_restart_only_when_files_changed(w):
    w.spawns = {(320, 4): "蓝绿"}
    w.login_map = w.map = 320
    asked = []
    for changed, restarts in ((True, 1), (False, 0)):
        w.map = 320
        lp = loop(w, hide_pets=lambda ids, c=changed: asked.append(set(ids)) or c)
        assert run(w, 1, 320, lp=lp, rare=True)["restart"] == restarts
    assert asked == [{104, 144}] * 2


def test_spawns_and_escapes_are_recorded(w):
    import json
    w.spawns = {(10, 3): "紫"}
    run(w)
    rows = [json.loads(line) for line in open(w.tmp / "logs" / "spawn_events.jsonl", encoding="utf-8")]
    assert [(r["图"], r["点"], r["颜色"]) for r in rows] == [(10, 3, "紫")] and rows[0]["几秒后"] >= 4.85

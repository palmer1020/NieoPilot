"""伊特：假的觅食林，点对了才醒、才下树、才进战斗。"""
import contextlib
import datetime as dt
import json
import types

import numpy as np
import pytest

from pilot.act import bag, screen
from pilot.base import accounts, clock
from pilot.modes import ite as I
from pilot.modes import new_nieo_loop as N
from pilot.modes import wild_travel

BELLY = (170, 240, 175)


class Wood:
    """wakes(点, 第几次进图) 决定这一下叫不叫得醒；need 射几发以后点它才进战斗。"""

    def __init__(self):
        self.t = 1_798_000_000.0
        self.hour = 20
        self.map, self.visits = 414, 0
        self.wakes = lambda xy, visit: True
        self.need = 5
        self.clicks, self.did = [], []
        self.reset()

    def reset(self):
        self.down = self.menu = self.aim = self.fighting = False
        self.shots = self.pokes = 0
        self.visits += 1

    def sleep(self, s):
        self.t += s

    def grab(self):
        self.t += 0.1
        a = np.full((700, 1200, 3), 60, np.int32)
        if self.fighting:
            a[0, 0] = 1
            return a
        x, y = (823, 246) if self.down else (575, 170)
        a[y - 15:y + 15, x - 15:x + 15] = BELLY
        if not self.down:
            a[120:130, 560:575] = (250, 170, 20)        # 头顶的 Z
        if self.menu:
            a[615, 419] = 255
        return a

    def click(self, x, y, ui=False):
        self.clicks.append((x, y))
        if (x, y) == (570, 330):
            self.map = 419
        elif (x, y) == I.SHOOT_BTN:
            self.menu = self.down
        elif (x, y) == I.CROSS:
            self.aim = self.menu
        elif self.down and abs(x - 823) < 15 and abs(y - 246) < 15:
            if self.aim:
                self.shots, self.aim, self.menu, self.pokes = self.shots + 1, False, False, -1
            else:
                self.pokes += 1
                self.fighting = self.pokes >= 2 and self.shots >= self.need
        elif abs(x - 575) < 30 and abs(y - 175) < 20 and not self.down:
            self.down = self.wakes((x, y), self.visits)


@pytest.fixture
def wood(monkeypatch, tmp_path):
    w = Wood()

    def put(obj, **names):
        for k, v in names.items():
            monkeypatch.setattr(obj, k, v)

    def go():
        w.did.append("进图")
        w.map = 414
        w.reset()
        return True

    def beijing():
        return dt.datetime(2026, 12, 30, w.hour, tzinfo=clock.BEIJING) + dt.timedelta(seconds=w.t - 1_798_000_000)

    put(clock, beijing_now=beijing)
    monkeypatch.setattr("time.time", lambda: w.t)
    monkeypatch.setattr("time.sleep", w.sleep)
    put(accounts, LOGS_DIR=str(tmp_path))
    put(screen, grab=w.grab, click=w.click, last_map=lambda: w.map, save=lambda *a: "", held_s=0.0, say=lambda *a: None,
        reader=lambda: type("R", (), {"wait_map": lambda *a: w.map, "poll_map": lambda *a: None, "time": 0.0})(),
        game=lambda: type("G", (), {"mouse": type("M", (), {"hover_background": lambda *a: None})})())
    for m in (I, N):
        put(m, in_battle_panel=lambda a: a[0, 0, 0] == 1)
    w.guard, w.kicked, w.films = types.SimpleNamespace(stuck=""), False, []
    put(I, go_414=go, dialog_guard=lambda: contextlib.nullcontext(w.guard),
        ScreenRecorder=lambda name, folder: w.films.append(name) or contextlib.nullcontext())
    put(N.login, kicked=lambda: w.kicked)
    put(I.interact, _idle_s=lambda: 0)
    put(bag, prep_pets=lambda heal=(), lead=None: w.did.append("恢复") or True,
        heal_page1=lambda check_page=True: w.did.append("全恢复") or True)

    def fight(lp):
        assert w.fighting
        w.did.append("战斗")
        w.t += 30
        w.reset()
        lp.stats["caught"] += 1
        lp.pending_recover = ["橄榄"]
        lp.out_of_capsules = w.did.count("战斗") >= w.capsules
        return 414, w.t

    w.capsules = 2
    put(N.NewNieoLoop, fight=fight, wait_back_on_map=lambda self, timeout=15: True,
        full_restart=lambda self, home: w.did.append(("刷新", home)) or setattr(w, "kicked", False) or True)
    put(I.walk, map_ready=lambda: True)
    w.tmp = tmp_path
    return w


def run(w, **kw):
    lp = N.NewNieoLoop(pp_file=str(w.tmp / "pp.json"), emit=lambda *a: None)
    return I.run_ite(lp, **kw), lp


def notes(w):
    return [json.loads(x) for p in w.tmp.glob("ite_*.jsonl") for x in p.read_text(encoding="utf-8").splitlines()]


def test_wake_shoot_five_then_fight(wood):
    st, _ = run(wood)
    assert st["battles"] == st["caught"] == 2
    assert wood.did == [("刷新", 404), "进图", "战斗", "恢复", "战斗", "恢复"]       # 开局的恢复在刷新登录里
    assert wood.clicks.count(I.CROSS) == 10         # 每只正好 5 发


def test_changes_way_until_awake_and_keeps_it(wood):
    wood.wakes = lambda xy, visit: xy[1] < 165       # 只有偏上的点叫得醒
    st, _ = run(wood)
    assert st["battles"] == 2
    tries = [(tuple(n["做法"][0]), n["做法"][1], n["醒"]) for n in notes(wood) if n["步"] == "叫醒"]
    awake = [t for t in tries if t[2]]
    assert len({t[:2] for t in awake}) == 1
    failed = [t[:2] for t in tries if not t[2]]
    assert len(failed) == len(set(failed))          # 叫不醒的做法不重复
    assert wood.did.count("进图") == 1 + len(failed)  # 每次没成都出图再进图


def test_asleep_means_no_shooting(wood):
    wood.wakes = lambda xy, visit: False
    run(wood)
    assert I.SHOOT_BTN not in wood.clicks


def test_main_gives_up_after_15_minutes_alt_does_not(wood, monkeypatch):
    wood.wakes = lambda xy, visit: False
    t = wood.t
    run(wood)
    assert 900 < wood.t - t < 1000
    monkeypatch.setenv("NIEO_INSTANCE", "alt")
    wood.t = t
    run(wood)
    assert 3590 < wood.t - t < 3700                 # 到 21 点


def test_only_at_eight_in_the_evening(wood):
    wood.hour = 19
    st, _ = run(wood)
    assert not st["battles"] and not wood.did
    st, _ = run(wood, any_hour=True)
    assert st["battles"] == 2


def test_soft_stop(wood, monkeypatch):
    monkeypatch.setattr(N, "soft_stop_requested", lambda: wood.did.count("战斗") >= 1)
    st, _ = run(wood)
    assert st["battles"] == 1


def test_wait_changes_when_no_battle(wood):
    wood.need = 99
    run(wood)
    assert len({n["等下树"] for n in notes(wood) if n["步"] == "射完没进战斗"}) == 3


def test_alt_only_throws_capsules(wood, monkeypatch):
    monkeypatch.setenv("NIEO_INSTANCE", "alt")
    _, lp = run(wood)
    assert lp.fighter is I.CapsuleFight and "恢复" not in wood.did
    f = I.CapsuleFight.__new__(I.CapsuleFight)
    thrown = []
    f.capsule, f.capsule_order = lambda o: thrown.append(o) or True, lambda plan: ["橙"]
    assert f._round("stay_rare", 1) and thrown == [["橙"]]


def test_sleeping_belly_hidden_is_not_awake():
    a = np.full((700, 1200, 3), 60, np.int32)
    b = a.copy()
    a[155:185, 560:590] = BELLY
    assert I.find_ite(a) == (574, 169) and I.find_ite(b) is None
    assert I.reaction(a, b) and not I.reaction(a, a)
    b[120:130, 560:575] = (250, 170, 20)
    assert I.snore(b) >= I.SNORE_MIN


def test_teleported_to_419_counts_as_failure(monkeypatch):
    clicks, at = [], {"map": 404}

    def click(x, y):
        clicks.append((x, y))
        at["map"] = 414 if (x, y) == (600, 300) else 419

    log = type("R", (), {"wait_map": lambda *a: 414})()
    monkeypatch.setattr("time.sleep", lambda s: None)
    monkeypatch.setattr(wild_travel, "goto_home", lambda m: True)
    monkeypatch.setattr(I.walk, "map_ready", lambda: True)
    for k, v in dict(last_map=lambda: at["map"], click=click, reader=lambda: log, grab=lambda: None).items():
        monkeypatch.setattr(screen, k, v)
    assert not I.go_414()
    assert clicks == [(600, 300), (650, 480)]


def test_kicked_in_the_middle_logs_in_again(wood):
    real = N.NewNieoLoop.fight

    def fight(lp):
        wood.kicked = wood.did.count("战斗") == 0
        return real(lp)

    N.NewNieoLoop.fight = fight
    try:
        run(wood)
    finally:
        N.NewNieoLoop.fight = real
    assert [d for d in wood.did if d != "恢复"] == [("刷新", 404), "进图", "战斗", ("刷新", 404), "进图", "战斗"]
    assert wood.films == ["ite"]                    # 全程只录一段

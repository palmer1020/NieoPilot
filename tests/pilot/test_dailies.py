"""日常：顺序、跳过、续跑、不该点的时候不点。不碰游戏，画面用假的。"""
import json
import os
import types

import numpy as np
import pytest

from pilot.base.config import DATA_DIR
from pilot.base.stop import Stopped
from pilot.modes import dailies, release, happy_valley, map_gimmicks
from pilot.modes import shared


def fake(monkeypatch, name, value):
    """直接放进 shared 的字典。monkeypatch.setattr 会先取旧值，要的底层模块还没写好时会报错。"""
    monkeypatch.setitem(vars(shared), name, value)


def blank(value=0):
    return np.full((700, 1200, 3), value, np.uint8)


class Clock:
    """假时间：sleep 直接往前拨，循环上限不用真等。"""

    def __init__(self):
        self.now = 1000.0

    def time(self):
        self.now += 0.001
        return self.now

    def sleep(self, s):
        self.now += s


@pytest.fixture
def ui(monkeypatch):
    """假的共用函数。box 是当前弹着的框：None / "one" / "two"。"""
    clock = Clock()
    for m in (dailies, happy_valley, map_gimmicks):
        monkeypatch.setattr(m, "time", clock)
        monkeypatch.setattr(m, "check_stop", lambda *a: None, raising=False)
    s = types.SimpleNamespace(clock=clock, clicks=[], says=[], saves=[], box=None, frame=blank(), on_click=None,
                              handled=0, cleared=0, preps=[])

    def click(x, y, **kw):
        s.clicks.append((x, y))
        if s.on_click:
            s.on_click(x, y)

    def wait(f, to, dt=0.1):
        end = clock.time() + to
        while clock.time() < end:
            if f(s.frame):
                return s.frame
            clock.sleep(dt)
        return None

    def handle(**kw):
        s.handled += 1
        s.box = None
        return 0

    def clear(**kw):
        s.cleared += 1
        n, s.box = int(s.box is not None), None
        return n

    fakes = dict(click=click, wait=wait, grab=lambda: s.frame, say=lambda *a: s.says.append(" ".join(map(str, a))),
                 save=lambda name, a=None: s.saves.append(name) or name, dlg=lambda a: s.box is not None,
                 two_btn=lambda a: s.box == "two", handle_dialogs=handle, clear_dialogs=clear, last_map=lambda: 1,
                 nier_restart_due=lambda: False, prep_pets=lambda **kw: s.preps.append(kw) or True)
    for name, f in fakes.items():
        fake(monkeypatch, name, f)
    monkeypatch.setitem(dailies.BAG, "ready", None)
    monkeypatch.setitem(dailies.BAG, "opens", 0)
    monkeypatch.delenv("NIEO_NO_RELEASE", raising=False)
    return s


@pytest.fixture
def steps(monkeypatch):
    """换成假步骤，记下跑了哪些。results 里写谁失败、谁抛错。"""
    ran, results = [], {}

    def make(name):
        def step(**kw):
            ran.append((name, kw) if kw else name)
            r = results.get(name, True)
            if isinstance(r, BaseException):
                raise r
            return r
        return name, step
    monkeypatch.setattr(dailies, "STEPS", [make(n) for n, _ in dailies.STEPS])
    return ran, results


# ---------- run ----------

def test_failed_step_is_skipped_and_summed_up(ui, steps):
    ran, results = steps
    results.update(kloss=False, ocean=ValueError("坏了"))
    assert dailies.run("summon", "yiyou") is True
    assert ran == ["summon", "kloss", "ocean", "yiyou"]
    assert "fail_kloss" in ui.saves and "fail_ocean" in ui.saves
    assert "kloss ocean" in ui.says[-1]


@pytest.mark.parametrize("name", ["refresh", "follow"])
def test_login_failure_stops_everything(ui, steps, name):
    ran, results = steps
    results[name] = False
    assert dailies.run("refresh", "cdk") is False
    assert ran[-1] == name


def test_stop_file_is_not_swallowed(ui, steps):
    ran, results = steps
    results["kloss"] = Stopped("x")
    with pytest.raises(Stopped):
        dailies.run("kloss", "ocean")
    assert dailies.main(["kloss", "ocean"]) == 1
    assert "ocean" not in ran


def test_six_am_relogin_then_same_step(ui, steps, monkeypatch):
    ran, _ = steps
    due = iter([False, True, False])
    fake(monkeypatch, "nier_restart_due", lambda: next(due))
    monkeypatch.setattr(dailies, "a_relogin", lambda timers=True: ran.append(("relogin", timers)) or True)
    assert dailies.run("kloss", "yiyou")
    assert ran == ["kloss", ("relogin", True), "ocean", "yiyou"]


def test_six_am_relogin_failure_stops(ui, steps, monkeypatch):
    ran, _ = steps
    fake(monkeypatch, "nier_restart_due", lambda: True)
    monkeypatch.setattr(dailies, "a_relogin", lambda timers=True: False)
    assert dailies.run("yilu", "lanlan") is False
    assert ran == []


def test_release_can_be_switched_off(ui, steps, monkeypatch):
    ran, _ = steps
    monkeypatch.setitem(release.DATA, "大号可以放生", True)
    dailies.main(["yilu_release", "yilu_release"])
    dailies.main(["yilu_release", "yilu_release", "--no-release"])
    monkeypatch.setenv("NIEO_NO_RELEASE", "1")
    dailies.run("yilu_release", "lanlan")
    off = ("yilu_release", {"release": False, "dry": True})
    assert ran == [("yilu_release", {"release": True, "dry": False}), off, off, "lanlan"]


def test_bad_range_runs_nothing(ui, steps):
    assert dailies.main(["ocean", "kloss"]) == 1
    assert dailies.main(["没有"]) == 1
    assert steps[0] == []


# ---------- 背包 ----------

def test_yilu_prep_shares_the_follow_opening(ui, monkeypatch):
    monkeypatch.setattr(dailies, "instance", lambda: "main")
    assert dailies.a_follow()
    assert ui.preps[0]["lead"] == "斯特尔" and ui.preps[0]["follow"] == "鱼龙王"
    assert dailies.prep_for("依卢") and len(ui.preps) == 1
    assert dailies.prep_for("依卢") and len(ui.preps) == 2      # 只省一次


def test_alt_only_sets_follow(ui, monkeypatch):
    monkeypatch.setattr(dailies, "instance", lambda: "alt")
    assert dailies.a_follow()
    assert ui.preps == [{"bag": 1, "follow": "鱼龙王"}]
    assert dailies.BAG["ready"] is None


def test_lanlan_win_prep_covers_tower_until_bag_changes(ui):
    dailies.prep_for("岚岚胜后")
    assert dailies.BAG["ready"] == "勇者之塔"
    dailies.prep_for("岚岚")
    assert dailies.BAG["ready"] is None


# ---------- 资源点 ----------

def test_resource_normal(ui):
    def on_click(x, y):
        ui.box = {(100, 200): "two", dailies.TWO_OK: "one", dailies.RESULT_OK: None}[(x, y)]
    ui.on_click = on_click
    assert dailies.resource(100, 200, "矿")
    assert ui.clicks == [(100, 200), dailies.TWO_OK, dailies.RESULT_OK]
    assert ui.handled == 1


def test_resource_already_mined_today_counts_as_done(ui, monkeypatch):
    monkeypatch.setattr(dailies, "once_daily", lambda a: True)
    ui.on_click = lambda x, y: setattr(ui, "box", "one" if (x, y) == (100, 200) else None)
    assert dailies.resource(100, 200, "矿")
    assert dailies.TWO_OK not in ui.clicks


def test_resource_clicks_once_unless_spam(ui):
    assert not dailies.resource(100, 200, "矿", to=5)
    assert ui.clicks == [(100, 200)]
    ui.clicks.clear()
    assert not dailies.resource(100, 200, "矿", to=5, spam=0.3)
    assert len(ui.clicks) > 5 and set(ui.clicks) == {(100, 200)}


def test_missing_template_is_not_an_error(ui):
    assert dailies.find_tpl(blank(), "没有这张图.png", (0, 0, 100, 100)) is None


def test_route_goes_on_after_one_ore_fails(ui, monkeypatch):
    mined = []
    fake(monkeypatch, "goto_planet", lambda *a: True)
    fake(monkeypatch, "goto_click", lambda x, y, target, to: True)
    monkeypatch.setattr(dailies, "resource", lambda x, y, name, **kw: mined.append(name) or name != "20甲烷")
    assert dailies.a_ocean() is False
    assert mined == ["20甲烷", "21黄晶矿"]


# ---------- 遗忘领域、每月 ----------

def test_pray_stops_when_enough(ui, monkeypatch):
    ui.on_click = lambda x, y: setattr(ui, "box", None if (x, y) == dailies.ONE_OK else "one")
    hits = iter([True, False, True])
    fake(monkeypatch, "map_probe", lambda *a, **kw: next(hits))
    assert dailies.pray_arrows(need=2)
    arrows = [c for c in ui.clicks if c != dailies.ONE_OK]
    assert arrows == [dailies.pt(339, f"箭头{i}") for i in (1, 2, 3)]


def test_pray_without_box_fails(ui):
    assert dailies.pray_arrows() is False
    assert len(ui.clicks) == 1 and "p339_none" in ui.saves


@pytest.fixture
def monthly(monkeypatch):
    import sys
    import pilot.modes
    log = []
    m = types.ModuleType("pilot.modes.monthly")
    m.due = lambda key: True
    m.note_ok = lambda key: log.append(("ok", key))
    m.note_fail = lambda key, why: log.append(("fail", key))
    monkeypatch.setitem(sys.modules, "pilot.modes.monthly", m)
    monkeypatch.setattr(pilot.modes, "monthly", m, raising=False)
    return log


@pytest.mark.parametrize("change, want", [(80, "ok"), (2, "fail")])
def test_bee_only_recorded_when_line_changes(ui, monthly, monkeypatch, change, want):
    fake(monkeypatch, "diff", lambda a, b, box: change)
    dailies._bee_claim()
    assert monthly == [(want, "bee")]


def test_unlearned_monthly_items_are_never_clicked(ui, monthly):
    dailies._nono_renew()
    dailies._capsule_claim()
    assert ui.clicks == []
    assert monthly == [("fail", "renew"), ("fail", "capsule")]


# ---------- 欢乐谷 ----------

def at_valley(monkeypatch):
    fake(monkeypatch, "last_map", lambda: 40510)


def ship(a, on):
    x0, y0, x1, y1 = happy_valley.SHIP_BOX
    a[y0:y1, x0:x1] = (0, 200, 255) if on else (0, 0, 0)
    return a


def put_stone(ui, name):
    x, y = happy_valley.PT[name]
    ui.frame[y - 3:y + 3, x - 3:x + 3] = 200


def test_stone_game_follows_the_stones(ui, monkeypatch):
    """关掉捷径：点走小飞船 → 四处石子依次敲，第 4 处敲完出框。"""
    at_valley(monkeypatch)
    monkeypatch.setattr(happy_valley, "STONE_SHORTCUT", False)
    ship(ui.frame, True)
    order = ["石1A", "石2B", "石3A", "石4B"]

    def on_click(x, y):
        if (x, y) == happy_valley.PT["小飞船"]:
            ui.frame = ship(ui.frame.copy(), False)
        for i, name in enumerate(order):
            if (x, y) == happy_valley.PT[name]:
                if i == 3:
                    ui.box = "one"
                else:
                    put_stone(ui, order[i + 1])
    ui.on_click = on_click
    assert happy_valley.a_stone_game()
    assert happy_valley.PT["发射台"] not in ui.clicks
    assert ui.preps == [{"bag": 2, "follow": "丽莎布布"}]


def test_stone_game_gives_up_when_nothing_happens(ui, monkeypatch):
    at_valley(monkeypatch)
    monkeypatch.setattr(happy_valley, "STONE_SHORTCUT", False)
    assert happy_valley.a_stone_game() is False
    assert "stone_timeout" in ui.saves


def test_rocket_presses_on_red_light(ui, monkeypatch):
    at_valley(monkeypatch)

    def on_click(x, y):
        if len(ui.clicks) == 1:
            ui.frame[531:539, 200:210, 0] = 255
        else:
            ui.box = "one"
    ui.on_click = on_click
    assert happy_valley.a_rocket_game()
    assert ui.clicks == [happy_valley.PT["发射台"]] * 2


def test_fish_turning_point():
    turn = ("掉头", 900)
    assert not happy_valley._fish_ready(850, 860, turn)      # 还没到最右边
    assert happy_valley._fish_ready(890, 940, turn)
    assert not happy_valley._fish_ready(None, 940, turn)


# ---------- 33 → 34 ----------

def test_gem_gimmick_waits_drags_and_enters(ui, monkeypatch):
    x0, y0, x1, y1 = map_gimmicks.GEM_BOX
    hx0, hy0, hx1, hy1 = map_gimmicks.HOLE_BOX
    ui.frame[y0:y1, x0:x1] = (240, 210, 20)
    hole = iter([177, 177, 104])

    def grab():
        if drags:
            ui.frame[hy0:hy1, hx0:hx1, 1] = next(hole, 104)
        return ui.frame
    drags = []
    fake(monkeypatch, "grab", grab)
    fake(monkeypatch, "drag", lambda *a: drags.append(a))
    fake(monkeypatch, "reader", lambda: types.SimpleNamespace(wait_map=lambda m, t: m))
    monkeypatch.setattr(map_gimmicks, "ensure_cursor_in_game", lambda *a: False)
    assert map_gimmicks.mystery_passage_to_square()
    assert len(drags) == 1 and ui.clicks == [map_gimmicks.ENTER_34]


def test_gem_not_stable_means_no_drag(ui, monkeypatch):
    fake(monkeypatch, "drag", lambda *a: pytest.fail("不该拖"))
    assert map_gimmicks.mystery_passage_to_square() is False
    assert "gem_not_stable" in ui.saves


# ---------- 数据 ----------

def test_template_list_covers_every_template_in_code():
    import re
    with open(os.path.join(DATA_DIR, "templates_dailies.json"), encoding="utf-8") as f:
        listed = set(json.load(f))
    used = set()
    for m in (dailies, happy_valley, map_gimmicks):
        with open(m.__file__, encoding="utf-8") as f:
            used |= set(re.findall(r'"([\w]+\.png)"', f.read()))
    assert used == listed


ROUTES = ["a_kloss", "a_ocean", "a_yiyou", "a_volcano", "a_twins", "a_helka", "a_yunxiao", "a_luxio", "a_karan",
          "a_rooms", "a_tuoti_enter", "a_signin", "a_camp"]


@pytest.mark.parametrize("name", ROUTES)
def test_route_runs_through_when_game_cooperates(ui, monthly, monkeypatch, name):
    """每一步都顺利时整条路线走完：用到的坐标、共用函数、参数都对得上。"""
    ui.on_click = lambda x, y: setattr(ui, "box", "one")
    probes = {"石板倒": True, "人在落地点": False, "污渍1": True, "储存箱": True}
    reader = types.SimpleNamespace(wait_map=lambda m, t: m, poll_map=lambda: 56)
    easy = dict(goto_planet=lambda key, m: True, goto_other_galaxy=lambda g, p, m: True, map_ready=lambda: True,
                goto_click=lambda x, y, m, to: True, reader=lambda: reader, map_arrived=lambda m, r: lambda: True,
                xxabb=lambda b, a=None, pre=(), done=None, to=None, gap=0.1, battle=None: done(), ck=lambda key: None,
                hover=lambda x, y: None, diff=lambda a, b, box: 99, map_probe=lambda n, m, a=None: probes[n],
                wait_box_change=lambda b, box, to, thr=25, settle=0.4: b)
    for k, v in easy.items():
        fake(monkeypatch, k, v)
    monkeypatch.setattr(dailies, "resource", lambda *a, **kw: True)
    monkeypatch.setattr(map_gimmicks, "mystery_passage_to_square", lambda: True)
    assert getattr(dailies, name)()

"""周本：换周边界、断点续做、买之前核对数量、结果不明不重复花。不开游戏。"""
import datetime as dt
from types import SimpleNamespace

import numpy as np
import pytest

from pilot.modes import release, shared, weekly
from tests.pilot.fake_game import draw_two2

BLANK = np.zeros((700, 1200, 3), int)


class World:
    """假游戏：screen 是当前画面的名字，clicks 记点过哪里。"""

    def __init__(self, mp, tmp_path):
        self.now, self.clicks, self.typed, self.box, self.names = 0.0, [], [], None, set()
        self.mp, self.on_click = mp, lambda xy: None
        for name, f in {
            "say": lambda *a: None, "save": lambda *a, **k: "shot", "grab": lambda: BLANK, "click": self.click,
            "wait": self.wait, "dialog_kind": lambda a: self.box, "type_digits": lambda s, clear=0: self.typed.append(s),
            "match": lambda a, name, x, y, thr=15: name in self.names, "mode_start": lambda: True,
            "goto_planet": lambda *a: True, "reconnect": lambda *a, **k: True, "last_map": lambda: 0,
            "handle_dialogs": lambda **k: None, "clear_dialogs": lambda **k: None, "map_ready": lambda: True,
            "back_online": lambda **k: True, "kicked": lambda: False,
        }.items():
            mp.setitem(vars(shared), name, f)
        mp.setattr(weekly, "time", SimpleNamespace(time=lambda: self.now, sleep=self.sleep))
        mp.setattr(weekly, "check_stop", lambda where="": None)
        mp.setattr(weekly, "WEEK_DIR", str(tmp_path))
        mp.delenv("NIEO_NO_RELEASE", raising=False)
        mp.setitem(release.DATA, "大号可以放生", True)
        mp.delenv("NIEO_INSTANCE", raising=False)

    def sleep(self, s):
        self.now += s

    def click(self, x, y):
        self.clicks.append((x, y))
        self.on_click((x, y))

    def wait(self, f, to=0):
        self.now += 0.1
        return BLANK if f(BLANK) else None


@pytest.fixture
def world(monkeypatch, tmp_path):
    return World(monkeypatch, tmp_path)


@pytest.mark.parametrize("now, key", [
    (dt.datetime(2026, 12, 25, 23, 59), "2026-12-19"),
    (dt.datetime(2026, 12, 26, 0, 0), "2026-12-26"),
    (dt.datetime(2026, 12, 29, 12, 0), "2026-12-26"),
    (dt.datetime(2027, 1, 1, 23, 59), "2026-12-26"),
])
def test_week_starts_on_saturday_midnight(now, key):
    assert weekly.week_key(now) == key


def test_other_accounts_do_not_touch_main_record(world, monkeypatch):
    monkeypatch.setenv("NIEO_INSTANCE", "alt")
    weekly._week_mark("贾斯汀", True)
    monkeypatch.setenv("NIEO_INSTANCE", "main")
    assert weekly.week_done() == {}


def test_broken_record_is_not_read_as_empty(world):
    weekly._week_mark("贾斯汀", True)
    with open(weekly._week_file(weekly.week_key()), "w") as f:
        f.write("{")
    with pytest.raises(ValueError):
        weekly.week_done()


# ---------- 整套 ----------

def fake_steps(monkeypatch, ran, bad=()):
    def make(name, good):
        def f():
            ran.append(name)
            if name in bad:
                raise RuntimeError("坏了")
            return good
        return f, (good,)
    goods = dict(zip(weekly.STEP_NAMES, (True, "bought", True, True, True, "win")))
    monkeypatch.setattr(weekly, "steps", lambda potion=True: {n: make(n, g) for n, g in goods.items()})


def test_weekly_resumes_after_a_broken_step(world, monkeypatch):
    ran = []
    fake_steps(monkeypatch, ran, bad=("瞭望露台金豆",))
    weekly.weekly_all()
    assert ran == list(weekly.STEP_NAMES)
    assert not weekly.weekly_steps_done()
    ran.clear()
    fake_steps(monkeypatch, ran)
    weekly.weekly_all()
    assert ran == ["瞭望露台金豆"]
    assert weekly.weekly_steps_done()


@pytest.mark.parametrize("env, arg", [("1", None), (None, False)])
def test_no_release_skips_only_release(world, monkeypatch, env, arg):
    if env:
        monkeypatch.setenv("NIEO_NO_RELEASE", env)
    ran = []
    fake_steps(monkeypatch, ran)
    done = weekly.weekly_all(release=arg)
    assert ran == list(weekly.STEP_NAMES[1:])
    assert "放生" not in done


def test_fudai_not_used_when_not_bought(world, monkeypatch):
    ran = []
    fake_steps(monkeypatch, ran, bad=("金豆福袋",))
    weekly.weekly_all(release=False)
    assert "用福袋" not in ran


def test_nothing_runs_when_login_fails(world, monkeypatch):
    monkeypatch.setitem(vars(shared), "mode_start", lambda: False)
    ran = []
    fake_steps(monkeypatch, ran)
    weekly.weekly_all(release=False)
    assert ran == []


def test_complete_needs_master_cup(world, monkeypatch):
    from pilot.modes import master_cup
    for n in weekly.STEP_NAMES:
        weekly._week_mark(n, True)
    monkeypatch.setattr(master_cup, "remaining", lambda: {"火": 1})
    assert weekly.weekly_steps_done() and not weekly.weekly_complete()
    monkeypatch.setattr(master_cup, "remaining", dict)
    assert weekly.weekly_complete()


# ---------- 数量框 ----------

class Dialog:
    """假数量框：填数、读数、确认、取消都有真的后果。"""

    def __init__(self, world, mp, afford=9000, result="one", misread=None):
        self.w, self.open, self.value, self.bought = world, True, 1, []
        self.afford, self.result, self.misread = afford, result, misread
        mp.setattr(weekly, "qty_box", lambda a: self.open)
        mp.setattr(weekly, "read_qty", lambda: self.misread or self.value)
        world.mp.setitem(vars(shared), "type_digits", self.type)
        world.names |= {"lab_buy_coin.png"}
        world.on_click = self.click

    def type(self, s, clear=0):
        assert clear >= 5       # 原来的数要先删掉
        self.value = min(int(s), self.afford)

    def click(self, xy):
        if xy == tuple(weekly.QTY["确认"]) and self.open:
            self.open = False
            self.bought.append(self.value)
            self.w.box = self.result
            if self.result == "fail":
                self.w.box = "one"
                self.w.names.add("buy_fail.png")
        elif xy == tuple(weekly.QTY["取消"]):
            self.open = False
        elif xy == tuple(weekly.ONE_OK):
            self.w.box = None
            self.w.names.discard("buy_fail.png")


def test_buy_cards_exact_amount(world, monkeypatch):
    d = Dialog(world, monkeypatch)
    assert weekly.buy_cards(300) == (9000, 300)
    assert d.bought == [300] and world.box is None


def test_buy_cards_never_over_cap(world, monkeypatch):
    d = Dialog(world, monkeypatch, afford=99999)
    weekly.buy_cards(20000)
    assert d.bought == [weekly.CARD_CAP]


def test_buy_cards_stops_when_number_differs(world, monkeypatch):
    d = Dialog(world, monkeypatch, misread=5000)
    assert weekly.buy_cards(300) == (5000, None)
    assert d.bought == [] and not d.open


def test_buy_cards_look_does_not_buy(world, monkeypatch):
    d = Dialog(world, monkeypatch)
    assert weekly.buy_cards(300, confirm=False) == (9000, 0)
    assert d.bought == []


def test_buy_cards_unknown_dialog_untouched(world, monkeypatch):
    Dialog(world, monkeypatch)
    world.names.clear()
    assert weekly.buy_cards(300) is None
    assert world.clicks == []


@pytest.mark.parametrize("result, want", [("one", "bought"), ("fail", "already"), (None, "unverified")])
def test_buy_fudai_results(world, monkeypatch, result, want):
    d = Dialog(world, monkeypatch, result=result)
    assert weekly.buy_fudai() == want
    assert d.bought == [4]


def test_buy_fudai_wrong_number_not_confirmed(world, monkeypatch):
    d = Dialog(world, monkeypatch, misread=44)
    assert weekly.buy_fudai() == "unverified"
    assert d.bought == []


def test_shop_not_found_never_buys(world, monkeypatch):
    monkeypatch.setattr(weekly, "open_lab_shop", lambda: True)
    assert weekly.lab_buy_fudai() == "fail"
    assert tuple(weekly.LAB["福袋按钮"]) not in world.clicks


def test_buying_stops_after_failure(world, monkeypatch):
    got = iter([5000, None, 5000])
    monkeypatch.setattr(weekly, "_lab_buy_once", lambda n, confirm=True: next(got))
    assert weekly.lab_buy_cards(12000) == 5000


# ---------- 瞭望露台金豆 ----------

def test_gold_resumes_and_stops_on_unknown_result(world, monkeypatch):
    weekly._week_mark("瞭望露台金豆_n", 2)
    monkeypatch.setattr(weekly, "npc_open", lambda *a, **k: True)
    monkeypatch.setattr(weekly, "qty_box", lambda a: False)
    rewards = iter([True, False])
    monkeypatch.setattr(weekly, "gold_reward_30", lambda a: next(rewards))
    world.box = "two2"
    assert weekly.gold_buy_week() is False
    ok = weekly.two_xy("two2")
    assert world.clicks.count(ok) == 2
    assert weekly.week_done()["瞭望露台金豆_n"] == 3 and weekly.week_done()["瞭望露台金豆_待核实"]
    world.clicks.clear()
    assert weekly.gold_buy_week() is False      # 待核实时一下都不点
    assert world.clicks == []


def test_gold_buys_only_what_is_left(world, monkeypatch):
    weekly._week_mark("瞭望露台金豆_n", 4)
    monkeypatch.setattr(weekly, "npc_open", lambda *a, **k: True)
    monkeypatch.setattr(weekly, "qty_box", lambda a: False)
    monkeypatch.setattr(weekly, "gold_reward_30", lambda a: True)
    world.box = "two"
    assert weekly.gold_buy_week() is True
    assert world.clicks.count(weekly.two_xy("two")) == 1


# ---------- 苏克、福袋、贾斯汀 ----------

def test_suke_closed_on_weekdays(world, monkeypatch):
    monkeypatch.setattr(weekly, "beijing_now", lambda: dt.datetime(2026, 12, 28, 0, 0))
    assert weekly.suke_gold_exchange() is False
    assert world.clicks == []


@pytest.mark.parametrize("misread, bought", [(None, [10]), (1, [])])
def test_suke_checks_number(world, monkeypatch, misread, bought):
    monkeypatch.setattr(weekly, "beijing_now", lambda: dt.datetime(2026, 12, 27, 23, 59))
    monkeypatch.setattr(weekly, "open_suke", lambda: True)
    d = Dialog(world, monkeypatch, misread=misread)
    assert weekly.suke_gold_exchange() is bool(bought)
    assert d.bought == bought


def test_missing_fudai_template_is_not_done(world, monkeypatch):
    monkeypatch.setattr(weekly, "fudai_ready", lambda: False)
    monkeypatch.setattr(weekly, "use_fudai", lambda *a, **k: pytest.fail("不该用"))
    assert weekly.use_fudai_week() is False


def test_use_fudai_continues_from_count(world, monkeypatch):
    weekly._week_mark("金豆福袋_已用", 3)
    monkeypatch.setattr(weekly, "fudai_ready", lambda: True)
    asked = []
    monkeypatch.setattr(weekly, "use_fudai", lambda n, on_used: (asked.append(n), on_used()))
    assert weekly.use_fudai_week() is True
    assert asked == [1] and weekly.week_done()["金豆福袋_已用"] == 4


@pytest.mark.parametrize("how, want", [("bought", [False, False, True]), ("already", [True])])
def test_fudai_not_found(world, monkeypatch, how, want):
    """自己刚买的没找到，多半是没认出来，不能记成做完。"""
    weekly._week_mark("金豆福袋", how)
    monkeypatch.setattr(weekly, "fudai_ready", lambda: True)
    monkeypatch.setattr(weekly, "use_fudai", lambda n, on_used: None)
    monkeypatch.setitem(weekly.FUDAI_STATE, "not_found", True)
    assert [weekly.use_fudai_week() for _ in want] == want


def test_bought_is_remembered_as_bought(world, monkeypatch):
    """整套跑下来，记录里要分得清是这次买的。"""
    monkeypatch.setitem(vars(shared), "mode_start", lambda: True)
    monkeypatch.setattr(weekly, "steps", lambda potion=True: {"金豆福袋": (lambda: "bought", ("bought", "already"))})
    assert weekly.weekly_all()["金豆福袋"] == "bought"


def test_justin_retries_until_win(world, monkeypatch):
    from pilot.modes import lanlan
    results, fights = iter(["lose", "win", "win"]), []

    class Fight:
        potion = True

        def fight_seq(self, plan, timeout):
            fights.append((plan, self.potion))
            return next(results)

    monkeypatch.setattr(lanlan, "new_fight", Fight)
    monkeypatch.setitem(vars(shared), "prep_pets", lambda **k: True)
    monkeypatch.setitem(vars(shared), "in_battle_panel", lambda a: True)
    monkeypatch.setattr(weekly, "open_jiasi", lambda: True)
    monkeypatch.setattr(weekly, "answer_and_accept", lambda: True)
    assert weekly.run(potion=False) == "win"
    assert fights == [("weekly", False)] * 2


def test_justin_accepts_the_challenge(game, monkeypatch):
    """「接受 / 取消」和玩家邀请长得一样，在这里要点接受。"""
    draw_two2(game, invite=True)
    game.on_click = lambda x, y: game.clear() if (x, y) == tuple(weekly.JIASI["接受"]) else None
    assert weekly.answer_and_accept()
    assert game.clicks[-1] == tuple(weekly.JIASI["接受"])


def test_justin_no_fight_when_talk_fails(world, monkeypatch):
    monkeypatch.setitem(vars(shared), "prep_pets", lambda **k: True)
    monkeypatch.setattr(weekly, "open_jiasi", lambda: False)
    assert weekly.run() == "enter_fail"
    assert tuple(weekly.JIASI["首领"]) not in world.clicks


def test_npc_open_gives_up(world):
    assert weekly.npc_open((100, 100), lambda a: False, "人", to=3, gap=0.5, drift=8) is False
    assert len(world.clicks) == 6 and len(set(world.clicks)) == 5


def test_qty_box_probe():
    a = np.zeros((700, 1200, 3), int)
    a[330:380, 510:690] = (20, 60, 130)
    a[342:366, 562:632] = 255
    a[465:488, 455:540] = a[465:488, 645:730] = (40, 120, 220)
    assert weekly.qty_box(a)
    a[465:488, 645:730] = 0
    assert not weekly.qty_box(a)

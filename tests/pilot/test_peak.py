"""巅峰：两个号怎么握手、配到路人怎么办、每回合出什么。"""
import threading

import numpy as np
import pytest

from pilot.modes import peak, shared


@pytest.fixture
def quiet(monkeypatch, tmp_path):
    monkeypatch.setattr(peak, "SYNC", str(tmp_path / "peak"))
    monkeypatch.setattr(peak, "RESULTS", str(tmp_path / "results.jsonl"))
    monkeypatch.setattr(peak, "check_stop", lambda where="": None)
    for name in ("say", "save", "click", "hover"):
        monkeypatch.setitem(vars(shared), name, lambda *a, **k: None)
    peak.clear_sync()


def make(monkeypatch, me, rounds=5):
    monkeypatch.setattr(peak, "instance", lambda: me)
    return peak.Worker(rounds)


def play(monkeypatch, results, me="alt", rounds=2):
    w = make(monkeypatch, me, rounds)
    logins, left = [], list(results)
    monkeypatch.setattr(w, "login", lambda together: logins.append(together) or True)

    def one():
        w.met = left[0] != "lost"
        return left.pop(0)
    monkeypatch.setattr(w, "round", one)
    return w, w.run(), logins


def test_counts_only_real_battles(quiet, monkeypatch):
    w, code, logins = play(monkeypatch, ["refresh", "win", "lost", "cancel", "lose"])
    assert code == 0 and w.finished == 2
    assert logins == [True, True, False, True]      # 没握手就失败的，不用等另一个号
    assert w.tries == 5                             # 走不到面板的那次不算，两边的次数才对得上
    assert peak.told("alt_quit")


def test_refused_twice_gives_up(quiet, monkeypatch):
    assert play(monkeypatch, ["refused", "refused"])[1] == 3


def test_heal_once_and_after_full_battle(quiet, monkeypatch):
    """开头恢复一次；刷新后不恢复；小号打完整场后才再恢复，大号不用。"""
    w, _, _ = play(monkeypatch, ["win"], rounds=1)
    assert w.heal
    w, _, _ = play(monkeypatch, ["win"], me="main", rounds=1)
    assert not w.heal


def test_stranger_told_to_other(quiet, monkeypatch):
    """大号配到路人：马上刷新；还在排队的小号看到通知就取消。"""
    main, alt = make(monkeypatch, "main"), make(monkeypatch, "alt")
    monkeypatch.setattr(shared.WF, "enemy_color_stable", lambda grab, to: ("红", None))
    monkeypatch.setitem(vars(shared), "grab", lambda: None)
    monkeypatch.setitem(vars(shared), "dialog_kind", lambda a: None)
    monkeypatch.setattr(peak, "battle_frame", lambda a: False)
    assert main.fight() == "refresh"
    assert alt.queue() == "cancel"


@pytest.mark.parametrize("alt_sees, same", [("灰", True), ("红", False)])
def test_both_must_recognize(quiet, monkeypatch, alt_sees, same):
    main, alt = make(monkeypatch, "main"), make(monkeypatch, "alt")
    sees = {"m": "粉", "a": alt_sees}
    monkeypatch.setitem(vars(shared), "grab", None)
    monkeypatch.setattr(shared.WF, "enemy_color_stable", lambda grab, to: (sees[threading.current_thread().name], None))
    out = {}
    threads = [threading.Thread(target=lambda w=w, n=n: out.update({n: w.is_partner()}), name=n) for n, w in (("m", main), ("a", alt))]
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    assert out == {"m": same, "a": same}


def test_alt_enters_first(quiet, monkeypatch):
    """两边都准备好后，大号要等小号点了「多精灵」才点。"""
    clicks = []
    monkeypatch.setattr(peak, "hover_click", lambda x, y: clicks.append(threading.current_thread().name))
    monkeypatch.setattr(peak, "goto_arena", lambda: True)
    monkeypatch.setattr(peak, "open_panel", lambda: True)
    monkeypatch.setattr(peak.Worker, "queue", lambda self: "timeout")
    ws = {n: make(monkeypatch, n) for n in ("main", "alt")}
    for w in ws.values():
        w.heal = False
    threads = [threading.Thread(target=w.round, name=n) for n, w in ws.items()]
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    assert clicks == ["alt", "main"]


class FakeFight:
    def __init__(self):
        self.did = []

    def skill(self, n):
        self.did.append(n)
        return True

    def switch_to(self, color, dead):
        self.did.append(color)
        return True


def rounds(monkeypatch, me, steps):
    """steps：每一步是出手时场上的颜色，或 "死"。"""
    f = FakeFight()
    m, own = peak.Moves(me, f), [None]
    monkeypatch.setitem(vars(shared), "grab", lambda: None)
    monkeypatch.setattr(shared.WF, "own_color", lambda a: own[0])
    for s in steps:
        if s == "死":
            m.on_dead(None)
        else:
            own[0] = s
            m.on_round(1)
    return f.did


def test_main_moves(quiet, monkeypatch):
    did = rounds(monkeypatch, "main", ["灰", "死"] + ["蓝绿"] * 7)
    assert did == [1, "蓝绿", 4, 4, 4, 4, 4, 3, 3]


def test_alt_moves(quiet, monkeypatch):
    did = rounds(monkeypatch, "alt", ["粉", "死", "红", "死", "死", "死", "灰", "灰", "死", "蓝绿"])
    assert did == [1, "红", 1, "墨绿", "墨绿", "灰", 1, 2, "蓝绿", 1]


def test_grey_not_dead_before_first_skill(quiet, monkeypatch):
    f = FakeFight()
    monkeypatch.setattr(shared.WF, "own_color", lambda a: "灰")
    assert peak.Moves("main", f).on_dead(None) is False and f.did == []


def test_alt_refreshes_when_second_pet_is_wrong(quiet):
    m = peak.Moves("alt", None)
    assert m.on_enemy("灰", "红") == "refresh"
    assert peak.Moves("alt", None).on_enemy("灰", "蓝绿") is None


def test_team_ok():
    assert peak.team_ok(["灰", "蓝绿", "灰", "灰", "灰", "灰"])
    assert peak.team_ok(["灰", "灰", None, "灰", "蓝绿", "灰"])
    assert not peak.team_ok(["红", "粉", "亮紫", "黄", "亮蓝", "橄榄"])
    assert not peak.team_ok([None] * 6)


def test_panel_by_color():
    a = np.zeros((700, 1200, 3), int)
    assert not peak.panel_open(a)
    a[340:420, 550:630] = (40, 120, 220)
    a[345:380, 550:630] = (240, 120, 30)
    a[495:575, 270:930] = (10, 60, 130)
    assert peak.panel_open(a)

"""经验升级：算经验、看阵容、打病态的顺序、什么时候停。"""
import datetime as dt
from types import SimpleNamespace

import numpy as np
import pytest

from pilot.act import screen
from pilot.base.clock import BEIJING
from pilot.modes import exp_level as X
from pilot.modes import shared


def at(day, hour, minute=0):
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=BEIJING)


def test_exp():
    """12-23 在游戏里量的：16 级升下一级要 1021，50 级要 9563。"""
    assert abs(X.total_exp(17) - X.total_exp(16) - 1021) <= 1
    assert abs(X.total_exp(51) - X.total_exp(50) - 9563) <= 1
    assert X.total_exp(100) == 1250000
    assert X.fights_left(99, 37127, 13129) == 2         # 向下取整
    assert X.fights_left(100, 0, 13129) == 0


def test_hours_and_week():
    assert [X.in_hours(25, at(29, h, m)) for h, m in ((5, 59), (6, 0), (17, 34), (17, 35), (18, 0))] == [False, True, True, False, False]
    assert X.week_key(at(28, 5)) == "2026-12-21" and X.week_key(at(28, 6)) == "2026-12-28"       # 28 号是周一


def row(slot, color, pid=4, lv=90, need=100, priority=False):
    return {"slot": slot, "color": color, "id": pid, "lv": lv, "need": need, "priority": priority}


def lineup():
    return [row(1, "粉"), row(2, "亮紫"), row(3, "黄"), row(4, "红", 366, priority=True), row(5, "棕"), row(6, "蓝绿", 34, priority=True)]


def test_lineup():
    rows = lineup()
    assert X.wrong(rows) == ""
    assert [r["color"] for r in X.trainees(rows)] == ["棕", "红", "蓝绿"]        # 没先手的先上
    assert "六种颜色" in X.wrong(rows[:5])
    assert "六种颜色" in X.wrong(rows[:5] + [row(6, "棕", priority=True)])
    assert "没先手" in X.wrong(rows[:5] + [row(6, "蓝绿")])
    assert "没认准" in X.wrong(rows[:5] + [row(6, "蓝绿", lv=None, priority=True)])


# ---------- 打 ----------

@pytest.fixture
def fight(monkeypatch):
    monkeypatch.setattr(screen, "reader", lambda: SimpleNamespace(poll_map=lambda: None))
    f = X.fighter_class()()
    st = {"own": "粉", "did": [], "alive": True, "foes": 1}
    monkeypatch.setattr(X, "foes_left", lambda a: st["foes"])
    monkeypatch.setattr(X.time, "sleep", lambda s: None)
    monkeypatch.setattr(f, "grab", lambda: None)
    monkeypatch.setattr(f, "emit", lambda *a: None)
    monkeypatch.setattr(f, "skill", lambda n: st["did"].append((st["own"], n)) or True)
    monkeypatch.setattr(f, "escape", lambda: st["did"].append("逃") or True)
    monkeypatch.setattr(f, "_my_turn", lambda c: True)

    def switch(c, dead):
        st["own"] = c
        st["did"].append(c)
        return True
    monkeypatch.setattr(f, "switch_to", switch)
    monkeypatch.setattr(shared.WF, "own_color", lambda a: st["own"])
    monkeypatch.setattr(X, "in_battle_panel", lambda a: st["alive"])
    monkeypatch.setattr(X, "dead_panel", lambda a: not st["alive"])
    monkeypatch.setitem(vars(shared), "wait", lambda f_, to: "画面")
    monkeypatch.setattr(f, "play", lambda on_dead, on_round, to: st.update(dead=on_dead, turn=on_round))
    f.boss(["棕", "红", "蓝绿"])
    return f, st


def test_boss_order(fight):
    """自爆 → 该隐一串 → 换波克尔马上同生共死 → 没先手的 → 有先手的。"""
    f, st = fight
    st["turn"](1)
    st["turn"](2)                               # 自爆后等血条空了再换
    for r in range(3, 13):
        st["turn"](r)
    assert st["did"] == [("粉", 1), "亮紫"] + [("亮紫", n) for n in (1, 3, 3, 4, 4, 2, 2, 4, 1)] + ["黄", ("黄", 3)]
    st["did"].clear()
    assert st["dead"](None) is False            # 1 滴血时血条是空的，不是真倒下
    st["alive"] = False
    st["dead"](None)
    st["turn"](13)
    st["turn"](14)
    st["dead"](None)
    st["turn"](15)
    assert st["did"] == ["棕", ("棕", 1), ("棕", 1), "红", ("红", 1)] and f.boke_down


def test_flees_when_two_foes_left(fight):
    """该隐打完对方还剩两只：不换波克尔，直接逃。"""
    f, st = fight
    for r in range(1, 12):
        st["turn"](r)
    st["did"].clear()
    st["foes"] = 2
    st["turn"](12)
    assert st["did"] == ["逃"] and not f.boke_down and f.destiny == 0


def test_foes_left():
    a = np.full((700, 1200, 3), 120, np.uint8)
    for x in X.DATA["对方六球"]["x"][:2]:
        a[478:493, x - 6:x + 7] = (240, 150, 40)
    assert X.foes_left(a) == 2


def test_boke_down_too_early(fight):
    """波克尔没出招就倒下：换一只上来就逃跑。"""
    f, st = fight
    st.update(own="黄", alive=False)
    st["dead"](None)
    st["turn"](5)
    assert st["did"] == ["蓝绿", "逃"] and f.boke_down


# ---------- 一整套 ----------

@pytest.fixture
def sim(monkeypatch, tmp_path):
    """假的一周：每打一场，要练的涨 13129。"""
    monkeypatch.setitem(vars(shared), "kicked", lambda: False)
    s = {"rows": lineup(), "gain": 13129, "results": [], "onehp": 0, "boke_dies": True}
    for name in ("say", "save", "map_ready", "close_bag"):
        monkeypatch.setitem(vars(shared), name, lambda *a, **k: True)
    monkeypatch.setattr(X, "_state_file", lambda: str(tmp_path / "exp.json"))
    monkeypatch.setattr(X, "check_stop", lambda where="": None)
    monkeypatch.setattr(X, "soft_stop_requested", lambda: False)
    monkeypatch.setattr(X, "in_hours", lambda spare=0: True)
    monkeypatch.setattr(X, "read_bag", lambda: [dict(r) for r in s["rows"]])
    monkeypatch.setattr(X, "heal", lambda rows: True)
    monkeypatch.setattr(X, "enter_boss", lambda: True)
    monkeypatch.setattr(X, "close_boxes", lambda: None)

    def one_hp():
        s["onehp"] += 1
        return True
    monkeypatch.setattr(X, "make_one_hp", one_hp)

    def boss(self, finishers):
        self.boke_down = s["boke_dies"]
        res = s["results"].pop(0) if s["results"] else "win"
        for r in s["rows"][3:]:
            exp = X.exp_now(r["lv"], r["need"]) + (s["gain"] if res == "win" else 0)
            while r["lv"] < 100 and X.total_exp(r["lv"] + 1) <= exp:
                r["lv"] += 1
            r["need"] = max(0, X.total_exp(r["lv"] + 1) - exp) if r["lv"] < 100 else 0
        return res
    monkeypatch.setattr(X, "fighter_class", lambda: type("F", (), {"boke_down": False, "destiny": 1, "boss": boss}))
    return s


def test_run_until_full(sim):
    """练满一只就停；输了不算次数；波克尔倒下过，下一场前要重新打到 1 滴血。"""
    sim["results"] = ["lose"]
    assert X.run() == 0
    st = X.load_state()
    assert any(r["lv"] == 100 for r in sim["rows"][3:])
    assert sim["onehp"] == st["wins"] + 1 and st["per_win"] > 0


def test_run_week_done(sim):
    sim["gain"] = 10
    assert X.run() == 0 and X.load_state()["wins"] == 100
    assert X.run() == 0 and sim["onehp"] == 100         # 打满了不再打


def test_run_stops(sim, monkeypatch):
    sim["gain"] = 0
    assert X.run() == 1 and sim["onehp"] == 1           # 赢了没经验
    assert X.load_state()["wins"] == 0
    sim.update(gain=10, results=["lose"] * 9, onehp=0)
    assert X.run() == 1 and sim["onehp"] == X.FAIL_MAX
    monkeypatch.setattr(X, "in_hours", lambda spare=0: False)
    assert X.run() == 1 and sim["onehp"] == X.FAIL_MAX


def test_boke_keeps_one_hp(sim):
    """波克尔没倒下就不用重打皮皮。"""
    sim["boke_dies"] = False
    assert X.run(3) == 0 and sim["onehp"] == 1


def test_destiny_runs_out(sim):
    """同生共死用满 5 次，波克尔要重新恢复、重新打到 1 滴血。"""
    sim["boke_dies"], sim["gain"] = False, 10
    assert X.run(11) == 0 and sim["onehp"] == 3


def test_bad_command():
    assert X.main([]) == X.main(["go"]) == X.main(["run", "x"]) == 2

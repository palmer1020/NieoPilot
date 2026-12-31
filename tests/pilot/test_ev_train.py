"""学习力：认数字、算场次、刷的流程。"""
from types import SimpleNamespace

import datetime as dt
import numpy as np
import pytest

from pilot.base.clock import BEIJING
from pilot.act import screen
from pilot.modes import ev_plan as P
from pilot.modes import ev_train as T
from pilot.modes import shared
from pilot.see import pet_panel as N

ZERO = dict.fromkeys(N.STATS, 0)


# ---------- 认数字 ----------

def panel(**nums):
    """用数字小图拼一张信息栏。"""
    a = np.zeros((700, 1200, 3), np.float32)
    a[..., 2] = 30
    for key, n in nums.items():
        x, y = N.START[key]
        for i, ch in enumerate(str(n)):
            cx, cy = round(x + N.PITCH * i + 4), round(y + 6)
            a[cy - 7:cy + 8, cx - 4:cx + 5, 0] = N.digits()[ch][0][:, 1:10] * 190 + 50
    return a


def test_reads_numbers(monkeypatch):
    monkeypatch.setattr(N, "_ink", lambda a: np.clip((a[..., 0] - 50) / 190, 0, 1).astype(np.float32))
    a = panel(id=306, ev_atk=0, ev_satk=4, ev_sp=255, ev_def=17, ev_sdef=98, ev_hp=136)
    assert N.read_number(a, "id") == 306
    assert N.read_ev(a) == {"atk": 0, "satk": 4, "sp": 255, "def": 17, "sdef": 98, "hp": 136}


def test_unsure_is_none(monkeypatch):
    """糊成一片的不猜；六项加起来超过 510 的也不信。"""
    monkeypatch.setattr(N, "_ink", lambda a: a[..., 0].astype(np.float32))
    assert N.read_number(np.full((700, 1200, 3), 0.5), "ev_hp") is None
    monkeypatch.setattr(N, "read_number", lambda a, key: 200)
    assert N.read_ev(None) is None


# ---------- 算场次 ----------

def apply(cur, p):
    return {s: (0 if s in p["clear"] else cur.get(s, 0)) + sum(k * n for k, n in p["stats"][s].items()) for s in N.STATS}


@pytest.mark.parametrize("left", [0, 7, 30])
def test_every_recommended_pet_is_reachable(left):
    for pid in P.SHEET:
        nature, target = P.recommended(pid)
        up = P.up_of(nature)
        p = P.plan({}, target, left, up)
        end = apply({}, p)
        assert max(end.values()) <= P.CAP and sum(end.values()) <= P.TOTAL
        assert all(end[s] >= target[s] if s == up else end[s] // 4 == target[s] // 4 for s in N.STATS), pid
        assert p["doubled"] <= left


def test_plan_is_short():
    """252 点：高级班 28 场，不去初级班凑。"""
    p = P.plan({}, {"atk": 252}, 0)
    assert (p["doubled"], p["plain"]) == (0, 28)


def test_too_much_must_be_cleared():
    assert P.plan({"atk": 9, "hp": 252}, {"hp": 252})["clear"] == ["atk"]
    assert P.plan({"hp": 254}, {"hp": 252})["clear"] == []


def test_doubled_first():
    p = P.plan({"atk": 8}, {"atk": 252, "sp": 252, "hp": 4}, 30, "sp")
    assert P.next_step(p, 30)[:1] == ("fight",) and P.next_step(p, 30)[4] == 18
    p["stats"] = {s: {**n, 18: 0, 2: 0} for s, n in p["stats"].items()}
    assert P.next_step(p, 3) == ("wait",)       # 双倍没用完，不能打普通的
    assert P.next_step(p, 0)[4] in (9, 1)


# ---------- 流程 ----------

@pytest.fixture
def sim(monkeypatch):
    """假的训练室：赢一场就加学习力。"""
    s = {"ev": dict(ZERO), "id": 306, "double": 0, "power": True, "fights": []}
    for name in ("say", "save", "map_ready", "handle_dialogs"):
        monkeypatch.setitem(vars(shared), name, lambda *a, **k: None)
    monkeypatch.setitem(vars(shared), "last_map", lambda: 485)
    for name in ("kicked", "nier_restart_due"):
        monkeypatch.setitem(vars(shared), name, lambda: False)
    monkeypatch.setattr(T, "check_stop", lambda where="": None)
    monkeypatch.setattr(T, "soft_stop_requested", lambda: False)
    monkeypatch.setattr(T.Trainer, "back", lambda self: T.prep())
    monkeypatch.setattr(T, "prep", lambda slot=1, heal=True: {"id": s["id"], "ev": dict(s["ev"]), "spares": []})

    def one(self, kind, stat, spares):
        s["fights"].append(kind)
        if s["power"]:
            s["ev"][stat] = min(255, s["ev"][stat] + int(kind) * (2 if s["double"] else 1))
        s["double"] = max(0, s["double"] - 1)
    monkeypatch.setattr(T.Trainer, "one", one)
    return s


def test_run_to_target(sim):
    assert T.Trainer({"atk": 252, "hp": 6}).run(1)
    assert sim["ev"]["atk"] == 252 and 4 <= sim["ev"]["hp"] <= 7


def test_run_uses_doubled(sim):
    sim["double"] = 30
    t = T.Trainer({"atk": 252, "sp": 252}, left=30)
    assert t.run(1) and t.left == 2
    assert sim["ev"]["atk"] >= 252 and len(sim["fights"]) == 28


def test_undeclared_double_stops_after_one(sim):
    sim["double"] = 30
    with pytest.raises(T.Halt, match="应该加 9，实际加 18"):
        T.Trainer({"atk": 252}).run(1)
    assert len(sim["fights"]) == 1


def test_no_power_waits_then_goes_on(sim, monkeypatch):
    sim.update(power=False, double=2)
    monkeypatch.setattr(T, "wait_power", lambda: sim.update(power=True, double=2) or True)
    t = T.Trainer({"atk": 36}, left=2)
    assert t.run(1) and sim["ev"]["atk"] == 36 and len(sim["fights"]) == 3


def test_soft_stop_while_waiting(sim, monkeypatch):
    sim["power"] = False
    monkeypatch.setattr(T, "wait_power", lambda: False)
    assert T.Trainer({"atk": 252}).run(1) is False


def test_waits_for_five_past_six(monkeypatch):
    now = [dt.datetime(2027, 1, 5, 21, 0, tzinfo=BEIJING)]
    monkeypatch.setattr(T, "beijing_now", lambda: now[0])
    monkeypatch.setattr(T, "check_stop", lambda where="": None)
    monkeypatch.setattr(T, "soft_stop_requested", lambda: False)
    for name in ("say", "save"):
        monkeypatch.setitem(vars(shared), name, lambda *a, **k: None)

    class Clock:
        @staticmethod
        def sleep(s):
            now[0] += dt.timedelta(seconds=s)
    monkeypatch.setattr(T, "time", Clock)
    assert T.wait_power()
    assert now[0] == dt.datetime(2027, 1, 6, 6, 5, tzinfo=BEIJING)


def test_no_power_after_waiting_stops(sim, monkeypatch):
    sim["power"] = False
    monkeypatch.setattr(T, "wait_power", lambda: True)
    with pytest.raises(T.Halt, match="没电"):
        T.Trainer({"atk": 252}).run(1)
    assert len(sim["fights"]) == 2


def test_never_clears(sim):
    sim["ev"]["satk"] = 100
    with pytest.raises(T.Halt, match="不自动清"):
        T.Trainer({"atk": 252}).run(1)
    assert sim["fights"] == []


def test_wrong_pet_stops(sim):
    t = T.Trainer({"atk": 252})
    t.look_up({"id": 306})
    t.look_up({"id": None})             # 序号没认准，不当成换了精灵
    with pytest.raises(T.Halt):
        t.look_up({"id": 568})


# ---------- 对战 ----------

@pytest.fixture
def fight(monkeypatch):
    """states 是四格技能现在的样子；hit 里的技能会让对方掉血。"""
    monkeypatch.setattr(screen, "reader", lambda: SimpleNamespace(poll_map=lambda: None))
    f = T.fighter_class()([1, 2, 3], set(), ["红"])
    st = {"states": ["blue"] * 4, "hit": {3}, "did": []}
    monkeypatch.setattr(f, "_open_panel", lambda *a: True)
    monkeypatch.setattr(f, "grab", lambda: None)
    monkeypatch.setattr(f, "emit", lambda *a: None)
    monkeypatch.setattr(f, "escape", lambda: st["did"].append("逃") or True)
    monkeypatch.setattr(T, "own_hp", lambda a: st.get("hp", 1.0))
    monkeypatch.setattr(T, "skill_states", lambda a: st["states"])

    def skill(n):
        st["did"].append(n)
        f.hurt = n in st["hit"]
        return True
    monkeypatch.setattr(f, "skill", skill)
    return f, st


def test_skips_useless_skills(fight):
    f, st = fight
    for r in range(1, 7):
        f.on_round(r)
    assert st["did"] == [1, 1, 2, 2, 3, 3] and f.bad == {1, 2}


def test_flees_without_pp(fight):
    f, st = fight
    st["states"] = ["grey"] * 3 + ["blue"]
    f.on_round(1)
    assert st["did"] == ["逃"] and f.no_pp
    assert f.pp_potion() is False


def test_pet_down_then_flee(fight, monkeypatch):
    """要刷的这只倒下：换一只上来，下一回合逃跑，不出招。血多的时候倒下，刚才那招以后不用。"""
    f, st = fight
    monkeypatch.setattr(shared.WF, "own_color", lambda a: "灰")
    monkeypatch.setattr(f, "switch_to", lambda c, dead: st["did"].append(c) or True)
    f.on_round(1)
    f.on_dead(None)
    f.on_round(2)
    assert st["did"] == [1, "红", "逃"] and 1 in f.bad


# ---------- 命令行 ----------

def test_parse():
    assert T.parse(["run", "2", "atk=252", "--double", "30"]) == (
        ["run", "2"], {"atk": 252}, {"left": 30, "as_id": None, "skills": [1, 2, 3, 4]})
    for bad in ([], ["run"], ["run", "7"], ["look", "3", "atk"], ["run", "1", "gong=3"], ["run", "1", "--skills", "5"], ["clear"]):
        assert T.main(bad) == 2

"""大师杯：每周计划、断点续打、退出码、打法钩子。"""
import datetime as dt
import json
from types import SimpleNamespace

import pytest

from pilot.base.clock import BEIJING
from pilot.modes import lanlan, master_cup as mc, shared

from test_lanlan import FakeWild

MON = dt.date(2026, 12, 28)


@pytest.fixture
def cup(tmp_path, monkeypatch):
    g = SimpleNamespace(results=[], fought=[], entered=True, recovers=0, screen=None, due=[], starts=[])
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"weeks": {MON.isoformat(): {"机械系": 1, "战斗系": 2}},
                                "cycle_start": "2027-01-04", "cycle": [{"战斗系": 40}, {"飞行系": 40}, {"机械系": 40}]}),
                    encoding="utf-8")
    monkeypatch.setattr(mc, "PLAN_FILE", str(plan))
    monkeypatch.setattr(mc, "LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(mc, "nier_day", lambda now=None: MON + dt.timedelta(days=1))
    monkeypatch.setattr(mc, "check_stop", lambda where="": None)
    monkeypatch.setattr(mc, "soft_stop_requested", lambda: False)
    monkeypatch.setattr(mc, "goto_cup_map", lambda: True)
    monkeypatch.setattr(mc, "open_type", lambda t: g.fought.append(t) or g.entered)
    monkeypatch.setattr(mc, "fighter_class", lambda: None)
    monkeypatch.setattr(lanlan, "result_probe", lambda a: g.screen)
    monkeypatch.setattr(lanlan, "new_fight", lambda cls=None: SimpleNamespace(fight=lambda esc: g.results.pop(0)))

    def reconnect(**kw):
        g.recovers += 1
        return True
    for name, f in {"say": lambda *a: None, "save": lambda *a: None, "grab": lambda: None, "click": lambda *a: None,
                    "map_ready": lambda: True, "prep_pets": lambda **k: True, "clear_dialogs": lambda **k: 0,
                    "nier_restart_due": lambda: bool(g.due and g.due.pop()), "kicked": lambda: False, "reconnect": reconnect,
                    "mode_start": lambda **k: g.starts.append(k) or True}.items():
        monkeypatch.setitem(vars(shared), name, f)
    monkeypatch.delenv("NIEO_INSTANCE", raising=False)
    return g


def test_week_starts_monday_six(monkeypatch):
    assert mc.week_start(dt.datetime(2026, 12, 28, 5, 59, tzinfo=BEIJING)) == dt.date(2026, 12, 21)
    assert mc.week_start(dt.datetime(2026, 12, 28, 6, 0, tzinfo=BEIJING)) == MON


def test_week_plan(cup):
    assert mc.week_plan(MON) == {"机械系": 1, "战斗系": 2}
    assert mc.week_plan(dt.date(2027, 1, 11)) == {"飞行系": 40}
    assert mc.week_plan(dt.date(2027, 1, 25)) == {"战斗系": 40}
    assert mc.week_plan(dt.date(2026, 12, 7)) == {}


def test_real_plan_names_are_valid():
    with open(mc.os.path.join(mc.DATA_DIR, "master_cup_plan.json"), encoding="utf-8") as f:
        p = json.load(f)
    assert {t for w in [*p["weeks"].values(), *p["cycle"]] for t in w} <= set(mc.TYPES)


def test_only_wins_count(cup):
    cup.results = ["lose", "win", "escape", "win", "win"]
    assert mc.week_session() == {"won": 3, "left": 0}
    assert len(cup.starts) == 1 and cup.starts[0]["bag2"] and not cup.recovers      # 开局刷新一次，核对背包二
    assert cup.fought == ["战斗系"] * 4 + ["机械系"]


def test_resume_from_record(cup):
    mc.add_win("战斗系")
    cup.results = ["win", "win"]
    assert mc.run() and cup.fought == ["战斗系", "机械系"]
    assert mc.run() and len(cup.fought) == 2        # 打满就不再开打


def test_alt_wins_are_separate(cup, monkeypatch):
    monkeypatch.setenv("NIEO_INSTANCE", "alt")
    mc.add_win("战斗系")
    monkeypatch.delenv("NIEO_INSTANCE")
    assert mc.wins() == {}


@pytest.mark.parametrize("screen, wins", [("win", {"战斗系": 1}), ("lose", {}), (None, {})])
def test_catch_up_only_on_win_box(cup, screen, wins):
    mc._pending("战斗系")
    cup.screen = screen
    mc.catch_up_win()
    mc.catch_up_win()
    assert mc.wins() == wins


def test_catch_up_ignores_other_week(cup):
    mc._pending("战斗系", MON - dt.timedelta(days=7))
    cup.screen = "win"
    mc.catch_up_win()
    assert mc.wins() == {}


def test_recover_is_bounded(cup):
    cup.entered = False
    assert not mc.run(max_recover=2)
    assert cup.recovers == 2 and len(cup.fought) == 3


def test_unfit_stops_at_once(cup):
    cup.entered = "unfit"
    assert not mc.run() and len(cup.fought) == 1 and cup.recovers == 0


def test_stuck_restart_flag_ends(cup, monkeypatch):
    monkeypatch.setitem(vars(shared), "nier_restart_due", lambda: True)
    assert not mc.run() and cup.recovers == 3 and cup.fought == []


def test_battle_timeout_recovers_then_continues(cup):
    cup.results = ["timeout", "win", "win", "win"]
    assert mc.run() and cup.recovers == 1 and mc.remaining() == {}


def test_time_limit(cup):
    assert mc.run(max_s=-1) and cup.fought == []


@pytest.mark.parametrize("won, left, code", [(3, 0, 0), (0, 0, 0), (2, 5, 1), (0, 5, 2)])
def test_exit_code(won, left, code):
    assert mc.exit_code({"won": won, "left": left}) == code


def test_bad_command(cup):
    assert mc.main([]) == 2 and mc.main(["week", "x"]) == 2 and cup.fought == []


def fight(monkeypatch, enemy, hps, res="win", **kw):
    seen = iter(hps)
    monkeypatch.setitem(vars(shared), "WF", SimpleNamespace(
        WildFight=FakeWild, own_color=lambda a: a.color, enemy_color=lambda a: enemy,
        enemy_color_stable=lambda grab, to: (enemy, None)))
    monkeypatch.setattr(mc, "enemy_hp", lambda a: next(seen))
    f = mc.fighter_class()(None, None, None, None)
    f.script, f.settle = [("黄", 1, False)] * len(hps), lambda wait=6: res
    return f.fight(**kw), f.acts


def test_skill_by_enemy_hp(monkeypatch):
    assert fight(monkeypatch, "红", [1.0, 0.5, 0.44, 0.1]) == ("win", [4, 4, 1, 1])


def test_flee_rules(monkeypatch):
    assert fight(monkeypatch, "黄", [1.0]) == ("escape", ["逃"])
    assert fight(monkeypatch, "红", [1.0] * 6) == ("escape", [4] * 5 + ["逃"])
    assert fight(monkeypatch, "红", [1.0], test_escape=True) == ("escape", ["逃"])


def test_no_result_box_is_unknown(monkeypatch):
    assert fight(monkeypatch, "红", [1.0], res=None)[0] == "unknown"


def test_open_type_stops_after_two_boxes(monkeypatch):
    clicks = []
    for name, f in {"say": lambda *a: None, "save": lambda *a: None, "grab": lambda: 0, "ck": clicks.append,
                    "wait": lambda f, to: 0 if f(0) else None, "dialog_kind": lambda a: "one",
                    "clear_dialogs": lambda **k: 1,
                    "in_battle_panel": lambda a: False}.items():
        monkeypatch.setitem(vars(shared), name, f)
    monkeypatch.setattr(mc.time, "sleep", lambda s: None)
    monkeypatch.setattr(mc, "check_stop", lambda where="": None)
    assert mc.open_type("水系") == "unfit"
    assert clicks == ["大师杯.1", "大师杯.水系", "大师杯.开始"] * 2

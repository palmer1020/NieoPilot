"""勇者之塔：失败就停、打法钩子。"""
from types import SimpleNamespace

import pytest

from pilot.modes import dailies, shared, tower

from test_lanlan import FakeWild


@pytest.fixture
def game(monkeypatch):
    g = SimpleNamespace(clicks=[], results=["win", "win"], exits=True, preps=[])
    reader = SimpleNamespace(wait_map=lambda m, to: g.exits if m == 108 else True)
    for name, f in {"say": lambda *a: None, "save": lambda *a: None, "grab": lambda: None,
                    "click": lambda *a: g.clicks.append(a), "last_map": lambda: 108, "map_ready": lambda: True,
                    "wait_box_change": lambda *a, **k: 1, "wait": lambda *a: 1, "reader": lambda: reader,
                    "in_battle_panel": None}.items():
        monkeypatch.setitem(vars(shared), name, f)
    monkeypatch.setattr(tower, "check_stop", lambda where="": None)
    monkeypatch.setattr(dailies, "prep_for", lambda k: g.preps.append(k) or True)
    monkeypatch.setattr(tower, "fight", lambda floor, n, timeout: g.results.pop(0))
    return g


def test_two_floors_then_exit(game):
    assert tower.a_tower()
    assert game.preps == ["勇者之塔"]
    assert game.clicks == [tower.DOOR, tower.SELECT, tower.FLOOR1, tower.EXIT]


def test_loss_stops_without_retry(game):
    game.results = ["lose", "win"]
    assert not tower.run()
    assert game.results == ["win"] and tower.EXIT not in game.clicks


def test_exit_must_reach_108(game):
    game.exits = False
    assert not tower.run()


def test_door_without_dialog(game, monkeypatch):
    monkeypatch.setitem(vars(shared), "wait_box_change", lambda *a, **k: None)
    assert not tower.run()
    assert game.clicks == [tower.DOOR]


def make(monkeypatch, script):
    monkeypatch.setitem(vars(shared), "WF", SimpleNamespace(WildFight=FakeWild, own_color=lambda a: a.color,
                                                      enemy_color=lambda a: None))
    f = tower.fighter_class()(None, None, None, None)
    f.script, f.settle = script, lambda wait=6: "win"
    return f


def test_skill_every_round(monkeypatch):
    f = make(monkeypatch, [(tower.STEL, 1, False)] * 3)
    assert f.fight(3) == "win" and f.acts == [3, 3, 3]


def test_dead_switches_before_fleeing(monkeypatch):
    f = make(monkeypatch, [(tower.STEL, 0, True), ("黄", 1, False)])
    assert f.fight(3) == "escape" and f.acts == [("死切", "黄"), "逃"]


def test_move_limit(monkeypatch):
    f = make(monkeypatch, [(tower.STEL, 1, False)] * 16)
    assert f.fight(3) == "escape" and f.acts == [3] * 15 + ["逃"]

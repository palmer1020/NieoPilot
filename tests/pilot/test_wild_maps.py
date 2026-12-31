import json
import os

import pytest

from pilot.base import config
from pilot.modes import wild_maps as W
from pilot.see import colors

MAPS = W.map_ids()
# 刷新点还没找全的图
INCOMPLETE = {26, 30, 43, 105, 106, 338}
WANTED = [320, 10, 11, 327, 404, 15, 30, 43, 16, 21, 22, 27, 54, 55, 105, 106, 60, 338, 49, 445]


def load(name):
    with open(os.path.join(config.DATA_DIR, name), encoding="utf-8") as f:
        return json.load(f)


ATTR = load("maps/new_map.json")["地图属性"]
STAND = load("maps/spawn_points.json")["_stand_ok"]


def on_screen(p):
    return 0 <= p[0] < config.GAME_LOGIC_W and 0 <= p[1] < config.GAME_LOGIC_H


def inside(p, box):
    return box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3]


def forbidden(mid):
    return ATTR.get(str(mid), {}).get("禁点", [])


@pytest.mark.parametrize("mid", MAPS)
def test_spawn_points(mid):
    for n, p in W.spawn_points(mid).items():
        assert on_screen(p["click"])
        assert not any(inside(p["click"], b) for b in forbidden(mid)), n
        for x0, y0, x1, y1 in p["scan"]:
            assert 0 <= x0 < x1 <= config.GAME_LOGIC_W and 0 <= y0 < y1 <= config.GAME_LOGIC_H
    assert W.unchecked_points(mid) <= set(W.spawn_points(mid))
    if mid not in INCOMPLETE:
        assert W.rare_only_points(mid) <= set(W.spawn_points(mid))


@pytest.mark.parametrize("mid", WANTED)
def test_wanted_maps_have_route_and_points(mid):
    assert W.route(mid)
    assert W.rare_colors(mid) or W.priority(mid)
    assert mid in INCOMPLETE or len(W.spawn_points(mid)) == 9


@pytest.mark.parametrize("mid", MAPS)
def test_route_connects(mid):
    steps, here = W.route(mid), None
    if not steps:
        return
    assert "world" in steps[0] and steps[-1]["to"] == mid
    for s in steps:
        assert len({"world", "click", "interact", "loop"} & set(s)) == 1
        for p in s.get("click", []) + s.get("loop", []) + ([s["confirm"]] if "confirm" in s else []):
            assert on_screen(p) and not any(inside(p, b) for b in forbidden(here))
        if "interact" in s:
            assert s["interact"] == [here, s["to"]]
        if "click" in s and "to" in s and W.exits(here, s["to"]):
            assert W.exits(here, s["to"])[0] == tuple(s["click"][-1])
        here = s.get("to", here)


@pytest.mark.parametrize("mid", MAPS)
def test_backup_goes_there_and_back(mid):
    b = W.backup(mid)
    if b is not None:
        for a, c in ((mid, b), (b, mid)):
            steps = W.switch_steps(a, c)
            assert steps and steps[-1]["to"] == c
        assert ATTR.get(str(mid), {}).get("备用图", b) == b


@pytest.mark.parametrize("mid", MAPS)
def test_colors_are_known(mid):
    assert set(W.priority(mid) + W.rare_colors(mid)) <= set(colors.PAL)


@pytest.mark.parametrize("mid", sorted(STAND))
def test_neutral_point_is_clear_of_spawns(mid):
    assert int(mid) in MAPS
    for p in STAND[mid]:
        assert on_screen(p) and not any(inside(p, b) for b in forbidden(mid))
    x, y = STAND[mid][0]
    detour = ATTR.get(mid, {}).get("点", {}).get("中立A", (x, y))
    for q in (x, y), detour:
        for n, p in W.spawn_points(mid).items():
            assert max(abs(p["click"][0] - q[0]), abs(p["click"][1] - q[1])) > 30, n


def test_map_attr():
    for mid, attr in ATTR.items():
        assert all(on_screen(p) for p in attr.get("点", {}).values()), mid
        for probe in attr.get("探针", {}).values():
            assert len(probe["box"]) == 4 and len(probe["rgb"]) == 3


def test_world_steps_exist_on_world_map():
    d = load("maps/new_map.json")
    ids = {"新地图." + p["name"]: p["map_id"] for p in d["第一层"]}
    for galaxy, g in d["星系"].items():
        ids.update({f"新地图.{galaxy}.{p['name']}": p["map_id"] for p in g["planets"]})
    for mid in MAPS:
        for s in W.route(mid):
            assert "world" not in s or ids[s["world"]] == s["to"]


def test_map_file_agrees_with_exits():
    d = load("maps/new_map.json")
    for s in d["切换点"]:
        pts = W.exits(s["from"], s["to"])
        assert not pts or tuple(s["xy"]) in pts, s


def test_resource_maps_are_runnable():
    for r in load("maps/resource_maps.json"):
        assert W.route(r["map"]) and W.priority(r["map"]) and W.backup(r["map"])


def test_battle_points():
    def walk(o):
        for v in o.values():
            if isinstance(v, dict):
                yield from walk(v)
            else:
                yield v
    d = load("points/对战.json")
    points = list(walk(d))
    assert all(len(p) == 2 and on_screen(p) for p in points)
    assert len({tuple(p) for p in points}) == len(points)
    assert {"切换战斗面板", "使用技能一", "使用技能四"} <= set(d)


def test_every_full_map_has_two_edge_points():
    """刷新点齐全的资源图，最边缘的至少两个点只给稀有。"""
    for mid in W.map_ids():
        if len(W.spawn_points(mid)) == 9 and W.backup(mid) and W.priority(mid) and not W.rare_visit(mid):
            assert len(W.rare_only_points(mid)) >= 2 or W.rare_colors(mid), mid

import json

import pytest

from pilot.act import screen, walk
from pilot.base.points import point
from pilot.see import maps


def test_points():
    assert point("新地图.帕诺星系.海洋星") == (345, 312)
    assert point("新地图.帕诺星系") == (269, 225)
    for bad in ("没有.这组", "新地图.没有", "新地图"):
        with pytest.raises(KeyError):
            point(bad)


def test_xxabb_order(game):
    assert not walk.xxabb((5, 5), a=(1, 1), pre=[(9, 9)], rounds=2, gap=0)
    assert game.clicks == [(9, 9), (1, 1), (5, 5), (5, 5)] * 2
    with pytest.raises(ValueError):
        walk.xxabb((5, 5))


def test_goto_click_stops_after_arrival(game):
    game.on_click = lambda x, y: len(game.clicks) == 2 and game.enter_map(11)
    assert walk.goto_click(1160, 380, 11)
    assert len(game.clicks) == 2


def test_goto_planet_skips_when_already_there(game):
    game.enter_map(20)
    assert walk.goto_planet("新地图.帕诺星系.海洋星", 20)
    assert game.clicks == []


def test_goto_planet_changes_galaxy(game):
    """世界地图停在别的星系页：直接点星球没反应，要点返回再选星系。"""
    page = ["卡兰星系"]

    def press(x, y):
        if (x, y) == point("新系统.地图"):
            game.paint(walk.WORLD_MAP_OPEN_BOX, walk.WORLD_MAP_OPEN_RGB)
        elif (x, y) == point("新地图.返回"):
            page[0] = "首页"
            game.paint((0, 0, 600, 600), (90, 0, 0))
        elif (x, y) == point("新地图.帕诺星系") and page[0] == "首页":
            page[0] = "帕诺星系"
            game.paint((0, 0, 600, 600), (0, 90, 0))
        elif (x, y) == point("新地图.帕诺星系.海洋星") and page[0] == "帕诺星系":
            game.clear()
            game.enter_map(20)

    game.on_click = press
    first = walk._arrive
    walk._arrive = lambda target, log, to: first(target, log, 2)
    try:
        assert walk.goto_planet("新地图.帕诺星系.海洋星", 20)
    finally:
        walk._arrive = first
    assert screen.last_map() == 20


def test_forbidden_spot(game, tmp_path, monkeypatch):
    (tmp_path / "new_map.json").write_text(json.dumps({"地图属性": {"22": {"禁点": [[100, 100, 200, 200]]}}}), "utf-8")
    monkeypatch.setattr(maps, "MAPS_DIR", str(tmp_path))
    maps._load.cache_clear()
    game.enter_map(22)
    screen.click(150, 150)
    assert game.clicks == []
    screen.click(150, 150, ui=True)
    screen.click(250, 150)
    assert game.clicks == [(150, 150), (250, 150)]
    maps._load.cache_clear()


def test_goto_planet_clicks_again_when_swallowed(game):
    """首页上的地点（实验室）第一下被吞，地图还开着，要再点一次。"""
    def press(x, y):
        if (x, y) == point("新系统.地图"):
            game.paint(walk.WORLD_MAP_OPEN_BOX, walk.WORLD_MAP_OPEN_RGB)
        elif (x, y) == point("新地图.实验室") and game.clicks.count((x, y)) == 2:
            game.clear()
            game.enter_map(5)

    game.on_click = press
    assert walk.goto_planet("新地图.实验室", 5)

import pytest

from pilot.act import bonus, screen
from pilot.base import stop
from tests.pilot.fake_game import draw_one


def draw(game):
    game.paint((340, 200, 860, 490), (255, 255, 255))
    for x in (400, 530, 663, 794):
        game.paint((x - 45, 280, x + 45, 370), (210, 0, 0))


def test_open(game):
    assert not bonus.bonus_open(screen.raw_grab())
    draw_one(game)
    assert not bonus.bonus_open(screen.raw_grab())
    draw(game)
    assert bonus.bonus_open(screen.raw_grab())


def test_waits_without_clicking(game, monkeypatch):
    draw(game)
    naps = []

    def nap(s):
        naps.append(s)
        if len(naps) == 3:
            game.clear()

    monkeypatch.setattr(bonus.time, "sleep", nap)
    screen.grab()
    assert len(naps) >= 3
    assert game.clicks == []


def test_can_be_stopped(game):
    draw(game)
    with open(stop.stop_file(), "w"):
        pass
    with pytest.raises(stop.Stopped):
        screen.grab()
    assert game.clicks == []

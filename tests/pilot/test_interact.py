"""进图机关：点对了画面才变，变了才走下一步。"""
import pytest

from pilot.act import interact as I


@pytest.fixture
def fast(game, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("time.time", lambda: now[0])
    monkeypatch.setattr("time.sleep", lambda s: now.__setitem__(0, now[0] + max(s, 0.01)))
    monkeypatch.setattr(I, "_put_cursor", lambda x, y: game.cursor.append((x, y)))
    monkeypatch.setattr(I, "_cursor_in_game", lambda: False)
    monkeypatch.setattr(game.log._changed, "wait", lambda t=None: now.__setitem__(0, now[0] + t))    # 等日志也走假时间
    game.cursor, game.drags, game.now = [], [], now
    game.mouse.drag_background = lambda *a, **k: (game.drags.append(a), game.on_drag(*a))
    game.on_drag = lambda *a: None
    return game


def test_pump_stops_when_pillar_rises(fast):
    fast.paint(I.PILLAR_BOX, (90, 100, 121))

    def press(x, y):
        if len(fast.clicks) == 11:
            fast.paint(I.PILLAR_BOX, (90, 90, 80))
        if len(fast.clicks) == 12:
            fast.enter_map(26)

    fast.on_click = press
    assert I.run_step(25, 26) and len(fast.clicks) == 12


def test_pump_gives_up(fast):
    fast.paint(I.PILLAR_BOX, (90, 100, 121))
    assert not I.run_step(25, 26) and len(fast.clicks) == 40


def test_gem(fast):
    """第一次没拖动，第二次才裂开、塌成洞。"""
    fast.paint(I.GEM_BOX, (240, 200, 40))
    fast.paint(I.HOLE_BOX, (120, 126, 110))

    def drag(*a):
        if len(fast.drags) == 2:
            fast.paint(I.HOLE_BOX, (200, 177, 60))
            t = fast.now[0]
            grab = fast.capture.grab

            def later():
                if fast.now[0] > t + 1:
                    fast.paint(I.HOLE_BOX, (117, 104, 97))
                return grab()

            fast.capture.grab = later

    fast.on_drag = drag
    fast.on_click = lambda x, y: fast.enter_map(34)
    assert I.run_step(33, 34)
    assert fast.drags == [(*I.GEM_FROM, *I.GEM_TO)] * 2 and fast.clicks == [I.HOLE] and fast.cursor


def test_statues(fast, monkeypatch):
    """真鼠标已经在游戏里就不动它。"""
    monkeypatch.setattr(I, "_cursor_in_game", lambda: True)
    fast.on_drag = lambda *a: len(fast.drags) == 6 and fast.enter_map(327)
    assert I.run_step(326, 327)
    assert not fast.cursor and len(fast.drags) == 6


def test_unknown(fast):
    assert not I.run_step(1, 2)

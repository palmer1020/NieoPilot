"""画布换算、量画布、截图缩放、点击。"""
import numpy as np
import pytest

import fake_win32
from pilot.base.capture import to_canvas
from pilot.base.mouse import Mouse
from pilot.base.window import GameWindow, find_canvas, letterbox

MOVE, DOWN, UP = 0x200, 0x201, 0x202


@pytest.fixture
def win32(monkeypatch):
    return fake_win32.install(monkeypatch)


@pytest.fixture
def window():
    w = GameWindow()
    w.hwnd = 1
    return w


def picture(w, h, box, color=(47, 167, 238)):
    a = np.zeros((h, w, 3), np.uint8)
    x, y, cw, ch = box
    a[y:y + ch, x:x + cw] = color
    return a


def test_letterbox():
    assert letterbox(1920, 1009) == pytest.approx((95.14, 0, 1729.71, 1009), abs=0.01)
    assert letterbox(1200, 1000) == pytest.approx((0, 150, 1200, 700))


def test_find_canvas_with_black_borders():
    assert find_canvas(picture(1920, 1009, (95, 0, 1730, 1009))) == pytest.approx((95, 0, 1730, 1009), abs=1)


def test_find_canvas_ignores_small_things_on_the_border():
    a = picture(1920, 1009, (95, 0, 1730, 1009))
    a[:200, 10:60] = 255
    assert find_canvas(a) == pytest.approx((95, 0, 1730, 1009), abs=1)


@pytest.mark.parametrize("box", [(600, 200, 700, 400), (0, 0, 0, 0)], ids=["太空图", "全黑"])
def test_find_canvas_refuses_doubtful_pictures(box):
    assert find_canvas(picture(1920, 1009, box)) is None


def test_bad_measure_keeps_the_old_canvas(win32, window):
    win32.client = (1920, 1009)
    assert window.measure(picture(1920, 1009, (95, 0, 1730, 1009)))
    before = window.get_current_viewport()
    assert not window.measure(picture(1920, 1009, (0, 0, 0, 0)))
    assert window.get_current_viewport() == before


def test_canvas_follows_the_window(win32, window):
    win32.client = (1920, 1009)
    window.measure(picture(1920, 1009, (95, 0, 1730, 1009)))
    x, y, w, h = window.get_current_viewport()
    win32.client = (960, 504.5)
    assert window.get_current_viewport() == pytest.approx((x / 2, y / 2, w / 2, h / 2))


def test_to_screen_adds_the_window_position(win32, window):
    win32.client, win32.origin = (2400, 1400), (-1920, 30)
    assert window.to_client(600, 350) == (1200, 700)
    assert window.game_to_screen(600, 350) == (-720, 730)


def test_capture_and_click_agree():
    """图上看到的点，点击时要落在同一个像素附近。"""
    client = picture(1920, 1009, (95, 0, 1730, 1009))
    box = find_canvas(client)
    gx, gy = 1045, 662
    x, y = int(box[0] + gx / 1200 * box[2]), int(box[1] + gy / 700 * box[3])
    client[y - 1:y + 3, x - 1:x + 3] = (255, 0, 0)
    a = to_canvas(client, box)
    assert a.shape == (700, 1200, 3)
    assert tuple(a[gy, gx]) == (255, 0, 0)


def test_click_moves_before_every_button(win32, window):
    Mouse(window).click_background(600, 350)
    assert [m[0] for m in win32.posted] == [MOVE, DOWN, MOVE, UP]
    assert {m[2:] for m in win32.posted} == {(600, 350)}


def test_drag_holds_the_button(win32, window, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    Mouse(window).drag_background(100, 100, 200, 300, steps=4)
    kinds = [m[0] for m in win32.posted]
    down, up = kinds.index(DOWN), kinds.index(UP)
    assert kinds.count(DOWN) == kinds.count(UP) == 1 and up == len(kinds) - 1
    assert all(m[1] == 1 for m in win32.posted[down:up])
    assert win32.posted[-1][2:] == (200, 300)


def test_overlay_click_gives_the_mouse_back(win32, window, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    win32.front = 99
    assert Mouse(window).click_overlay(600, 350)
    assert win32.real_clicks == [(1, (600, 350))] * 2
    assert win32.front == 99 and win32.cursor == (5, 5)


def test_overlay_does_not_click_another_window(win32, window, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    win32.front, win32.front_works = 99, False
    assert not Mouse(window).click_overlay(600, 350)
    assert win32.real_clicks == []

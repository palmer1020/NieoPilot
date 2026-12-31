"""启动、关闭、重启的先后顺序。"""
import contextlib

import numpy as np
import pytest

from pilot.base import accounts, config, game, screens
from pilot.base.capture import CaptureError


@pytest.fixture
def g(monkeypatch):
    """假的一台游戏：g.open 表示窗口在不在，g.did 记下做过什么。"""
    g = game.Game()
    g.open, g.did = False, []

    def find():
        g.window.hwnd = 11 if g.open else 0
        return g.open

    def spawn(_exe):
        g.did.append("启动")
        g.open = True
        return 77

    @contextlib.contextmanager
    def lock():
        g.did.append("上锁")
        yield
        g.did.append("开锁")

    monkeypatch.setattr(game, "use_real_pixels", lambda: None)
    monkeypatch.setattr(game.time, "sleep", lambda s: None)
    monkeypatch.setattr(config, "game_path", lambda: "Nieo.exe")
    monkeypatch.setattr(accounts, "launch_lock", lock)
    monkeypatch.setattr(accounts, "pin_pid", lambda pid: g.did.append(f"认 {pid}"))
    monkeypatch.setattr(screens, "maximize_game_on_right", lambda hwnd: g.did.append(f"放到屏上 {hwnd}"))
    monkeypatch.setattr(g.log, "start", lambda: None)
    monkeypatch.setattr(g.log, "wait_new_file", lambda after, timeout: True)
    monkeypatch.setattr(g.window, "find_window", find)
    monkeypatch.setattr(g, "_spawn", spawn)
    return g


def test_launch_holds_the_lock_until_the_window_is_placed(g):
    assert g.launch_game()
    assert g.did == ["上锁", "启动", "认 77", "放到屏上 11", "开锁"]


def test_launch_does_nothing_when_already_open(g):
    g.open = True
    assert g.launch_game() and g.did == []


def test_restart_stops_when_the_old_game_stays_open(g, monkeypatch):
    g.open = True
    monkeypatch.setattr(g, "close_game", lambda: False)
    assert not g.restart_game()
    assert g.did == []


def test_restart_waits_for_a_picture(g, monkeypatch):
    frames = [CaptureError(), np.zeros((10, 10, 3)), np.full((10, 10, 3), 200)]

    def client():
        frame = frames.pop(0)
        if isinstance(frame, Exception):
            raise frame
        return frame

    monkeypatch.setattr(g.capture, "client", client)
    assert g.restart_game() and frames == []

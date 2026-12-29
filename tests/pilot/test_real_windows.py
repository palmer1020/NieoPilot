"""在真的 Windows 上，用一个纯色小窗口代替游戏，检查系统接口调用没写错。"""
import os
import sys
import time

import pytest

if sys.platform != "win32":
    pytest.skip("只在 Windows 上跑", allow_module_level=True)

from pilot.base import accounts, screens
from pilot.base.capture import FastGrab
from pilot.base.window import GameWindow


@pytest.fixture
def blue_window():
    import tkinter

    root = tkinter.Tk()
    root.geometry("600x350+50+50")
    root.configure(bg="#2FA7EE")
    root.update()
    w = GameWindow()
    w.hwnd = int(root.wm_frame(), 16)
    yield w
    root.destroy()


def test_capture_a_real_window(blue_window):
    time.sleep(0.5)
    capture = FastGrab(blue_window)
    for _ in range(3):
        a = capture.grab()
    capture.close()
    assert a.shape == (700, 1200, 3)
    assert tuple(a[350, 600]) == (0x2F, 0xA7, 0xEE)


def test_monitors():
    found = screens.monitors()
    assert found and all(m["device"] for m in found)


def test_process_info():
    pid = os.getpid()
    assert "python" in accounts._process_name(pid).lower()
    assert 0 <= time.time() - accounts._process_start(pid) < 3600


def test_no_game_is_running():
    assert accounts.game_windows() == []

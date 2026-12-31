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


@pytest.fixture(scope="module")
def blue_window():
    """整个文件共用一个：同一进程里开两次 Tk，在 GitHub 的 Windows 上会偶尔报错。"""
    import tkinter

    root = tkinter.Tk()
    root.geometry("600x350+50+50")
    root.configure(bg="#2FA7EE")
    root.update()
    w = GameWindow()
    w.hwnd = int(root.wm_frame(), 16)
    w.redraw, w.root = root.update, root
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


def test_minimized_window_is_still_found_and_captured(blue_window, monkeypatch):
    """合上盖子时系统会把游戏最小化。找不到它的话，会以为游戏没开，再启动一个。"""
    import win32con
    import win32gui

    monkeypatch.setattr(accounts, "GAME_EXES", {os.path.basename(sys.executable).lower()})
    win32gui.ShowWindow(blue_window.hwnd, win32con.SW_MINIMIZE)
    time.sleep(0.3)
    assert win32gui.IsIconic(blue_window.hwnd)
    assert blue_window.hwnd in [w[0] for w in accounts.game_windows()]
    capture = FastGrab(blue_window)
    capture.grab()
    for _ in range(5):          # 真游戏自己会重画，这个小窗口要推一下
        blue_window.redraw()
        time.sleep(0.1)
    a = capture.grab()
    capture.close()
    assert not win32gui.IsIconic(blue_window.hwnd)
    assert tuple(a[350, 600]) == (0x2F, 0xA7, 0xEE)


def test_monitors():
    found = screens.monitors()
    assert found and all(m["device"] for m in found)


def test_process_info():
    pid = os.getpid()
    assert "python" in accounts._process_name(pid).lower()
    assert 0 <= time.time() - accounts._process_start(pid) < 3600


def test_no_game_window_is_found_when_the_game_is_closed():
    """枚举真的窗口，不能把别的程序认成游戏。"""
    if any(p.lower() in accounts.GAME_EXES for p in _running_programs()):
        pytest.skip("游戏正开着")
    assert accounts.game_windows() == []


def _running_programs():
    import csv
    import subprocess

    out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, errors="ignore").stdout
    return [row[0] for row in csv.reader(out.splitlines()) if row]


def test_every_screen_reports_its_own_real_size():
    """主屏和游戏屏缩放不同时，也要拿到真实分辨率。在另一个进程里查，不影响别的测试。"""
    import subprocess

    code = ("import win32api, win32con; from pilot.base import screens; from pilot.base.game import use_real_pixels; "
            "use_real_pixels(); m = screens.monitors(); "
            "real = [win32api.EnumDisplaySettings(d['device'], win32con.ENUM_CURRENT_SETTINGS) for d in m]; "
            "assert [(d['monitor'][2] - d['monitor'][0], d['monitor'][3] - d['monitor'][1]) for d in m] "
            "== [(r.PelsWidth, r.PelsHeight) for r in real]")
    subprocess.run([sys.executable, "-c", code], check=True)


def test_layout_guard_on_a_real_window(blue_window):
    import win32con
    import win32gui

    displays = screens.monitors()
    i = screens.monitor_of(displays[0]["monitor"], displays)
    win32gui.ShowWindow(blue_window.hwnd, win32con.SW_RESTORE)      # 前面的用例可能留它最大化着
    blue_window.redraw()
    assert not screens._in_place(blue_window.hwnd, i, displays)
    screens._maximize_on(blue_window.hwnd, displays[i])
    blue_window.redraw()
    assert screens._in_place(blue_window.hwnd, i, displays)
    win32gui.ShowWindow(blue_window.hwnd, win32con.SW_RESTORE)


def test_shift_esc_can_be_registered():
    """能登记，按下能收到。"""
    import ctypes
    import threading

    from pilot.base import hotkey

    pressed = threading.Event()
    t = threading.Thread(target=hotkey.on_shift_esc, args=(pressed.set,), daemon=True)
    t.start()
    time.sleep(0.5)
    assert t.is_alive()
    user32 = ctypes.windll.user32
    user32.PostThreadMessageW(t.native_id, hotkey.WM_HOTKEY, 1, 0)
    assert pressed.wait(3)
    user32.PostThreadMessageW(t.native_id, 0x0012, 0, 0)     # WM_QUIT
    t.join(3)

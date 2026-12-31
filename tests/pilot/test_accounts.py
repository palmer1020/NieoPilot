"""多开：每个号只认自己的窗口、日志和屏幕。"""
import os
import time

import pytest

from pilot.base import accounts, screens

SCREENS = [{"monitor": (i * 100, 0, i * 100 + 100, 100), "device": f"D{i}"} for i in range(8)]
UIDS = {"main": "100001", "alt": "100002"}


def on(screen):
    return (screen * 100, 0, screen * 100 + 100, 100)


@pytest.fixture
def pc(monkeypatch, tmp_path):
    """8 块屏的电脑。pc.wins 是开着的游戏，pc.uid 是各进程登录的号。"""
    class Pc:
        wins, uid = [], {}

    monkeypatch.setattr(accounts, "LOGS_DIR", str(tmp_path))
    monkeypatch.setattr(accounts, "REGISTRY", str(tmp_path / "instances.json"))
    monkeypatch.setattr(accounts, "LAUNCH_LOCK", str(tmp_path / "launch.lock"))
    monkeypatch.setattr(accounts, "GAME_LOG_DIR", str(tmp_path))
    monkeypatch.setattr(accounts, "_pinned_pid", 0)
    monkeypatch.setattr(accounts, "game_windows", lambda: Pc.wins)
    monkeypatch.setattr(accounts, "uid_of", lambda pid: Pc.uid.get(pid))
    monkeypatch.setattr(accounts, "load_local", lambda: {"uids": UIDS})
    monkeypatch.setattr(screens, "monitors", lambda: SCREENS)
    monkeypatch.setattr(screens, "load_local", lambda: {})
    monkeypatch.setenv("NIEO_INSTANCE", "main")
    return Pc


def test_default_slots():
    assert [screens.default_slots(i, 8) for i in screens.INSTANCES] == [(2, 3), (4, 5), (4, 6), (6, 7)]
    assert [screens.default_slots("main", n) for n in (1, 2, 3, 4)] == [(0, 0), (0, 1), (1, 2), (2, 3)]


def test_local_screens_win_only_when_both_are_plugged_in():
    local = {"screens": {"main": {"pilot": "D1", "game": "D0"}, "alt": {"pilot": "D1", "game": "D99"}}}
    assert screens.slots_for("main", SCREENS, local) == (1, 0)
    assert screens.slots_for("alt", SCREENS, local) == (4, 5)


def test_each_account_takes_the_window_on_its_screen(pc, monkeypatch):
    pc.wins = [(11, 1, on(3)), (22, 2, on(5))]
    assert accounts.bound_hwnd() == 11
    monkeypatch.setenv("NIEO_INSTANCE", "alt")
    assert accounts.bound_hwnd() == 22
    assert accounts.registry() == {"main": 1, "alt": 2}


def test_registered_window_is_kept_after_it_moves(pc):
    accounts.claim(1)
    pc.wins = [(11, 1, on(5)), (22, 2, on(3))]
    assert accounts.bound_hwnd() == 11


def test_never_takes_a_window_claimed_by_another(pc, monkeypatch):
    accounts.claim(1)
    monkeypatch.setenv("NIEO_INSTANCE", "alt")
    pc.wins = [(11, 1, on(0))]
    assert accounts.bound_hwnd() == 0


def test_never_takes_the_last_window_on_anothers_screen(pc, monkeypatch):
    monkeypatch.setenv("NIEO_INSTANCE", "alt")
    pc.wins = [(11, 1, on(3))]
    assert accounts.bound_hwnd() == 0


def test_logged_in_uid_beats_the_screen(pc):
    pc.wins = [(11, 1, on(3)), (22, 2, on(5))]
    pc.uid = {1: UIDS["alt"], 2: UIDS["main"]}
    assert accounts.bound_hwnd() == 22


def test_two_unknown_windows_are_not_guessed(pc):
    pc.wins = [(11, 1, on(0)), (22, 2, on(1))]
    assert accounts.bound_hwnd() == 0


def test_window_i_launched_comes_first(pc):
    accounts.pin_pid(2)
    pc.wins = [(11, 1, on(3)), (22, 2, on(0))]
    assert accounts.bound_hwnd() == 22


def test_log_is_the_first_one_created_after_the_process(pc, monkeypatch, tmp_path):
    created = {"log-1.log": 900, "log-2.log": 1003, "log-3.log": 1050}
    for name in created:
        (tmp_path / name).write_text("")
    monkeypatch.setattr(accounts, "_process_start", lambda pid: 1000)
    monkeypatch.setattr(os.path, "getctime", lambda p: created[os.path.basename(p)])
    assert os.path.basename(accounts.log_for_pid(1)) == "log-2.log"


def test_with_two_games_an_unknown_log_is_none(pc, monkeypatch, tmp_path):
    (tmp_path / "log-1.log").write_text("")
    monkeypatch.setattr(accounts, "log_for_pid", lambda pid: None)
    pc.wins = [(11, 1, on(3)), (22, 2, on(5))]
    assert accounts.instance_log() is None
    pc.wins = [(11, 1, on(3))]
    assert accounts.instance_log().endswith("log-1.log")


def test_launch_lock_is_exclusive_and_released(pc):
    with accounts.launch_lock():
        with pytest.raises(TimeoutError):
            accounts.launch_lock(timeout_s=0).__enter__()
        assert os.path.exists(accounts.LAUNCH_LOCK)
    assert not os.path.exists(accounts.LAUNCH_LOCK)


def test_stale_launch_lock_is_dropped(pc):
    with open(accounts.LAUNCH_LOCK, "w"):
        pass
    old = time.time() - 121
    os.utime(accounts.LAUNCH_LOCK, (old, old))
    with accounts.launch_lock(timeout_s=2):
        pass


def test_layout_guard(monkeypatch):
    """不在自己那块屏上最大化的放回去；挪不动的试两次就算了。"""
    import types

    from tests.pilot import fake_win32

    displays = [{"monitor": r, "work": r, "device": str(i)} for i, r in enumerate([(0, 0, 1000, 800), (1000, 0, 2000, 800)])]
    # 窗口：[位置, 是不是最大化, 挪不挪得动]
    wins = {1: [(0, 0, 1000, 800), True, True], 2: [(100, 100, 700, 600), False, True], 3: [(0, 0, 500, 400), False, False]}
    moved = []

    def place(h, _after, x, y, w, hh, _flags):
        moved.append(h)
        if wins[h][2]:
            wins[h][0] = (x, y, x + w, y + hh)

    def show(h, how):
        wins[h][1] = how == 3
        if how == 3 and wins[h][2]:
            wins[h][0] = displays[screens.monitor_of(wins[h][0], displays)]["work"]

    fake_win32.install(monkeypatch)
    import sys
    monkeypatch.setitem(sys.modules, "win32con", types.SimpleNamespace(
        SW_RESTORE=9, SW_MAXIMIZE=3, SW_SHOWMAXIMIZED=3, SWP_NOZORDER=4, SWP_NOACTIVATE=16))
    monkeypatch.setitem(sys.modules, "win32gui", types.SimpleNamespace(
        IsWindow=wins.__contains__, IsIconic=lambda h: False, GetWindowRect=lambda h: wins[h][0], SetWindowPos=place,
        ShowWindow=show, GetWindowPlacement=lambda h: (0, 3 if wins[h][1] else 1)))
    monkeypatch.setattr(screens, "monitors", lambda: displays)
    monkeypatch.setattr(screens, "_misses", {})

    asked = [("Pilot", 1, 0), ("游戏", 2, 1), ("没开的", 0, 1)]
    assert screens.enforce_layout(asked) == ["游戏放回第 2 块屏并最大化"]
    assert wins[2][0] == (1000, 0, 2000, 800) and moved == [2]
    assert screens.enforce_layout(asked) == [] and moved == [2]
    assert screens.enforce_layout([("卡住的", 3, 1)]) == []
    assert "不再自动挪" in screens.enforce_layout([("卡住的", 3, 1)])[0]
    n = len(moved)
    assert screens.enforce_layout([("卡住的", 3, 1)]) == [] and len(moved) == n

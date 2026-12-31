import os
import sys

import pytest

from pilot.base import process, stop
from pilot.base.store import write_json
from pilot.run import panel


class Started:
    def __init__(self, pid):
        self.pid, self.started = pid, float(pid)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """alive 里的进程号算在跑；开了什么记在 opened。"""
    class World:
        alive, opened, killed = {}, [], []

    w = World()
    w.alive, w.opened, w.killed, w.root = {}, [], [], tmp_path

    def start(argv, inst, path):
        w.opened.append((argv, inst))
        pid = 100 + len(w.opened)
        w.alive[pid] = float(pid)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("在跑")
        return Started(pid)

    monkeypatch.setattr(stop, "ROOT", str(tmp_path))
    monkeypatch.setattr(panel, "LOGS", str(tmp_path / "logs"))
    monkeypatch.setattr(process, "started_at", w.alive.get)
    monkeypatch.setattr(process, "start", start)
    monkeypatch.setattr(process.Proc, "kill", lambda p: (w.killed.append(p.pid), w.alive.pop(p.pid)))
    return w


def button(name):
    return next(b for b in panel.buttons("main") if b["名"] == name)


def test_one_thing_at_a_time(world):
    assert "开始" in panel.start("main", button("双塔"))
    assert panel.busy("main") == "双塔" and panel.log_tail("main") == "在跑"
    assert "先停下" in panel.start("main", button("日常"))
    assert panel.busy("alt") == ""
    assert len(world.opened) == 1


def test_stop_then_start_again(world):
    panel.start("main", button("双塔"))
    panel.stop("main", soft=True)
    assert os.path.exists(stop.soft_stop_file("main"))
    panel.tidy("main")
    assert os.path.exists(stop.soft_stop_file("main"))      # 还没停好，不能收走
    world.alive.clear()
    panel.tidy("main")
    assert not os.path.exists(stop.soft_stop_file("main"))
    assert "开始" in panel.start("main", button("日常"))


def test_other_peoples_stop_file_is_kept(world):
    with open(stop.stop_file("main"), "w", encoding="utf-8") as f:
        f.write("用户")
    assert "不是界面建的" in panel.start("main", button("双塔"))
    panel.tidy("main")
    assert os.path.exists(stop.stop_file("main")) and not world.opened


def test_stop_ends_the_guard_too(world):
    """守护不结束的话，停下的模式马上又被拉起来。"""
    for pid, name in ((7, "guard.lock"), (8, "day_scheduler.lock"), (9, "day_scheduler.json")):
        world.alive[pid] = float(pid)
        write_json(os.path.join(panel.LOGS, name), {"pid": pid, "started": float(pid)})
    assert panel.busy("main") == "全天自动"
    panel.stop("main", soft=False)
    assert world.killed == [7, 8]
    assert panel.busy("main") == "排程开的模式"      # 模式自己看到停止文件再退
    assert os.path.exists(stop.stop_file("main"))


def test_main_only_buttons():
    assert "全天自动" not in [b["名"] for b in panel.buttons("alt")]


def test_every_button_is_in_a_group():
    shown = [b["名"] for _title, bs in panel.groups() for b in bs]
    assert sorted(shown) == sorted(b["名"] for b in panel.buttons("main"))


@pytest.fixture
def qt(monkeypatch):
    if sys.platform != "win32":
        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")      # Windows 上开真窗口
    try:
        from PyQt6.QtWidgets import QApplication
    except ImportError as e:
        pytest.skip(f"没有 PyQt6：{e}")
    monkeypatch.setattr(panel, "game_log_path", lambda inst: None)
    return QApplication.instance() or QApplication([])


def test_window(world, qt):
    """跑起来以后模式按钮变灰，停好再亮；小号点不了大号才有的；清空日志只清界面。"""
    from pilot.run.panel_window import Panel

    w = Panel()
    w.show()
    qt.processEvents()
    btn = {item["名"]: b for b, item in w.modes}
    btn["双塔"].click()
    assert world.opened[0][1] == "main" and not btn["日常"].isEnabled()
    assert w.log_box.toPlainText() == "在跑" and "双塔" in w.windowTitle()
    w.clear_log()
    w.refresh()
    assert w.log_box.toPlainText() == "" and panel.log_tail("main") == "在跑"
    w.pick("alt")
    assert btn["日常"].isEnabled() and not btn["全天自动"].isEnabled()
    world.alive.clear()
    w.pick("main")
    assert btn["全天自动"].isEnabled()
    w.close()
    w = Panel()                     # 停着的时候重新打开：不显示上次留下的日志
    assert w.log_box.toPlainText() == "" and panel.log_tail("main") == "在跑"
    w.close()
    qt.processEvents()


def test_asks_for_the_game_folder_only_when_lost(world, qt, tmp_path, monkeypatch):
    from pilot.base import config
    from pilot.run import panel_window

    nieo = tmp_path / "nieo"
    (nieo / "NieoGame").mkdir(parents=True)
    (nieo / "NieoGame" / "Nieo.exe").touch()
    picks, asked = [str(tmp_path), str(nieo)], []       # 先选错，再选对
    monkeypatch.setattr(config, "LOCAL_FILE", str(tmp_path / "local.json"))
    monkeypatch.setattr(config, "nieo_dir", lambda: config.load_local(config.LOCAL_FILE).get("nieo") or _lost())
    monkeypatch.setattr(panel_window.QFileDialog, "getExistingDirectory",
                        lambda _w, title, _at: asked.append(title) or picks.pop(0))
    w = panel_window.Panel()
    w.locate_if_lost()
    assert len(asked) == 2 and str(nieo) in w.lbl_said.text()
    w.locate_if_lost()
    assert len(asked) == 2                              # 已经记下，不再问
    picks.append("")
    assert "没变" in w.locate()
    w.close()


def _lost():
    raise FileNotFoundError


def test_shift_esc_stops_every_account(world, monkeypatch):
    """没在界面里开的也要看得到停止文件；3 秒后收走，不挡下一次。"""
    now = [100.0]
    monkeypatch.setattr(panel.time, "time", lambda: now[0])
    monkeypatch.setattr(panel, "_hold_until", 0.0)
    panel.stop_all()
    for inst in panel.NAMES:
        panel.tidy(inst)
        assert os.path.exists(stop.stop_file(inst))
    now[0] += 4
    for inst in panel.NAMES:
        panel.tidy(inst)
        assert not os.path.exists(stop.stop_file(inst))


def test_preview_picture(world, qt):
    import numpy as np

    from pilot.run.panel_window import PREVIEW_H, PREVIEW_W, Panel

    w = Panel()
    a = np.zeros((700, 1200, 3), np.int32)
    a[:, 600:] = (200, 30, 40)
    w.frame.emit(a)
    pic = w.lbl_canvas.pixmap().toImage()
    assert (pic.width(), pic.height()) == (PREVIEW_W, PREVIEW_H)
    assert pic.pixelColor(400, 100).getRgb()[:3] == (200, 30, 40) and pic.pixelColor(50, 100).red() == 0
    w.frame.emit(None)
    assert "未找到" in w.lbl_canvas.text()
    w.close()


def test_login_commands(game, monkeypatch, capsys):
    from pilot.run import login as cmd

    monkeypatch.setitem(cmd.DO, "refresh", ("刷新登录", lambda: True))
    monkeypatch.setitem(cmd.DO, "login", ("仅登录", lambda: False))
    assert cmd.main(["refresh"]) == 0 and cmd.main(["login"]) == 1
    names = {b["名"]: b["命令"] for b in panel.buttons("alt")}
    assert names["🔄 刷新登录"] == ["pilot.run.login", "refresh"]


def test_layout_leaves_the_panel_alone_on_the_game_screen(monkeypatch):
    from pilot.base import screens

    seen = []
    monkeypatch.setattr(screens, "monitors", lambda: [])
    monkeypatch.setattr(screens, "enforce_layout", lambda windows: seen.append([w[0] for w in windows]) or [])
    monkeypatch.setattr(panel, "game_hwnd", lambda inst: 0)
    for slots in ((0, 1), (0, 0)):
        monkeypatch.setattr(screens, "slots_for", lambda inst, displays, slots=slots: slots)
        panel.layout(1)
    assert seen[0][0] == "Pilot" and "Pilot" not in seen[1] and "大号的游戏" in seen[1]

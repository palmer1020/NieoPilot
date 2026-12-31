"""操作界面：选号，点按钮开模式，看日志，停。按钮在 pilot/data/panel.json，窗口在 panel_window.py。

    python -m pilot.run.panel

一个号同时只开一件事。关掉界面不会停下正在跑的模式，再打开还能接着管。
"""
import json
import os
import time
from typing import List, Optional

from pilot.base import accounts, process, screens
from pilot.base.clock import beijing_now
from pilot.base.config import DATA_DIR, LOGS_DIR as LOGS
from pilot.base.stop import soft_stop_file, stop_file
from pilot.base.store import read_json, write_json

NAMES = {"main": "大号", "alt": "小号", "alt3": "小小号"}
MINE = "界面"           # 写在停止文件里，只删自己建的
TAIL = 20000            # 日志显示最后这么多字节


def buttons(inst: str) -> List[dict]:
    with open(os.path.join(DATA_DIR, "panel.json"), encoding="utf-8") as f:
        return [b for b in json.load(f)["按钮"] if inst in b.get("号", NAMES)]


def groups() -> List[tuple]:
    """[(框名, 按钮)]，按 panel.json 的分组排；没写进分组的归到「其他」。"""
    with open(os.path.join(DATA_DIR, "panel.json"), encoding="utf-8") as f:
        data = json.load(f)
    left = {b["名"]: b for b in data["按钮"]}
    out = [(title, [left.pop(n) for n in names if n in left]) for title, names in data["分组"].items()]
    return [(title, bs) for title, bs in out + [("其他", list(left.values()))] if bs]


def _state(inst: str) -> str:
    return os.path.join(LOGS, f"panel_{inst}.json")


def _proc(path: str) -> Optional[process.Proc]:
    """状态文件里记的那个进程，已经退了返回 None。"""
    d = read_json(path)
    if not d.get("started"):
        return None
    p = process.Proc(d["pid"], d["started"])
    return p if p.alive() else None


def _keepers(inst: str) -> list:
    """守护和排程。它们会自己再开模式，要停就得连它们一起结束。"""
    if inst != "main":
        return []
    found = [_proc(os.path.join(LOGS, name)) for name in ("guard.lock", "day_scheduler.lock")]
    return [p for p in found if p]


def busy(inst: str) -> str:
    """这个号正在跑什么；没有返回空。"""
    if _proc(_state(inst)):
        return read_json(_state(inst))["name"]
    if _keepers(inst):
        return "全天自动"
    if inst == "main" and _proc(os.path.join(LOGS, "day_scheduler.json")):
        return "排程开的模式"
    return ""


def _blocker(inst: str) -> str:
    """别人建的停止文件，不能替他删。"""
    for path in (stop_file(inst), soft_stop_file(inst)):
        if os.path.exists(path):
            with open(path, encoding="utf-8", errors="ignore") as f:
                if f.read().strip() != MINE:
                    return os.path.basename(path)
    return ""


def start(inst: str, button: dict) -> str:
    """开一个模式，返回给人看的一句话。"""
    now = busy(inst)
    if now:
        return f"{NAMES[inst]}正在跑「{now}」，先停下再开"
    other = _blocker(inst)
    if other:
        return f"有停止文件 {other}，不是界面建的。确定要跑就先点「删停止文件」"
    clear_stops(inst)
    path = os.path.join(LOGS, f"panel_{inst}_{beijing_now():%m%d_%H%M%S}.txt")
    p = process.start(button["命令"], inst, path)
    write_json(_state(inst), {"name": button["名"], "pid": p.pid, "started": p.started, "log": path})
    return f"{NAMES[inst]}开始「{button['名']}」"


def _put(path: str) -> None:
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write(MINE)


def stop(inst: str, soft: bool) -> str:
    """soft：打完这一场再停。游戏不会关。"""
    if not busy(inst):
        return f"{NAMES[inst]}没有在跑"
    for p in _keepers(inst):
        p.kill()
    _put(soft_stop_file(inst) if soft else stop_file(inst))
    return f"{NAMES[inst]}" + ("打完这一场就停" if soft else "马上停")


_hold_until = 0.0       # 在这之前不收停止文件


def stop_all() -> None:
    """Shift+Esc：所有号马上停，不是界面开的也停。停止文件留 3 秒让它们都看到，之后由 tidy 收走。"""
    global _hold_until
    _hold_until = time.time() + 3
    for inst in NAMES:
        for p in _keepers(inst):
            p.kill()
        _put(stop_file(inst))


def clear_stops(inst: str) -> str:
    for path in (stop_file(inst), soft_stop_file(inst)):
        if os.path.exists(path):
            os.remove(path)
    return "停止文件已删"


def tidy(inst: str) -> None:
    """停好以后收走界面自己建的停止文件，免得下次一开就停。"""
    if time.time() >= _hold_until and not busy(inst):
        for path in (stop_file(inst), soft_stop_file(inst)):
            if os.path.exists(path):
                with open(path, encoding="utf-8", errors="ignore") as f:
                    mine = f.read().strip() == MINE
                if mine:
                    os.remove(path)


def log_path(inst: str) -> str:
    """在跑的那个模式的日志；排程开的模式看排程记的日志。"""
    path = read_json(_state(inst)).get("log", "")
    if inst == "main" and _keepers(inst):
        path = read_json(os.path.join(LOGS, "day_scheduler.json")).get("log") or path
    return path if os.path.isfile(path) else ""


def log_tail(inst: str, since: int = 0) -> str:
    """日志末尾，since 是从第几个字节以后才要。"""
    path = log_path(inst)
    if not path:
        return ""
    with open(path, "rb") as f:
        f.seek(max(since, os.path.getsize(path) - TAIL))
        return f.read().decode("utf-8", "ignore")


def game_log_path(inst: str) -> Optional[str]:
    """这个号的游戏日志。只看登记，不去认窗口，免得替别的号登记。"""
    pid = accounts.registry().get(inst)
    return accounts.log_for_pid(pid) if pid else None


def game_hwnd(inst: str) -> int:
    """这个号的游戏窗口。只看登记，没有返回 0。"""
    pid = accounts.registry().get(inst)
    return next((h for h, p, _rect in accounts.game_windows() if p == pid), 0)


def layout(own_hwnd: int) -> List[str]:
    """界面放大号的 Pilot 屏，各号的游戏放各自的游戏屏。界面和游戏同一块屏时不动界面，免得一直盖住游戏。"""
    displays = screens.monitors()
    own, game = screens.slots_for("main", displays)
    windows = [("Pilot", own_hwnd, own)] if own != game else []
    windows += [(f"{name}的游戏", game_hwnd(inst), screens.slots_for(inst, displays)[1]) for inst, name in NAMES.items()]
    return screens.enforce_layout(windows)


def main() -> None:
    from pilot.run.panel_window import show

    show()


if __name__ == "__main__":
    main()

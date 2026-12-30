"""操作界面：选号，点按钮开模式，看日志，停。按钮在 pilot/data/panel.json。

    python -m pilot.run.panel

一个号同时只开一件事。关掉界面不会停下正在跑的模式，再打开还能接着管。
"""
import json
import os
from typing import List, Optional

from pilot.base import process
from pilot.base.clock import beijing_now
from pilot.base.config import DATA_DIR, ROOT
from pilot.base.stop import soft_stop_file, stop_file
from pilot.base.store import read_json, write_json

LOGS = os.path.join(ROOT, "logs")
NAMES = {"main": "大号", "alt": "小号", "alt3": "小小号"}
MINE = "界面"           # 写在停止文件里，只删自己建的
TAIL = 20000            # 日志显示最后这么多字节


def buttons(inst: str) -> List[dict]:
    with open(os.path.join(DATA_DIR, "panel.json"), encoding="utf-8") as f:
        return [b for b in json.load(f)["按钮"] if inst in b.get("号", NAMES)]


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


def clear_stops(inst: str) -> str:
    for path in (stop_file(inst), soft_stop_file(inst)):
        if os.path.exists(path):
            os.remove(path)
    return "停止文件已删"


def tidy(inst: str) -> None:
    """停好以后收走界面自己建的停止文件，免得下次一开就停。"""
    if not busy(inst):
        for path in (stop_file(inst), soft_stop_file(inst)):
            if os.path.exists(path):
                with open(path, encoding="utf-8", errors="ignore") as f:
                    mine = f.read().strip() == MINE
                if mine:
                    os.remove(path)


def log_tail(inst: str) -> str:
    """在跑的那个模式的日志末尾；排程开的模式看排程记的日志。"""
    path = read_json(_state(inst)).get("log", "")
    if inst == "main" and _keepers(inst):
        path = read_json(os.path.join(LOGS, "day_scheduler.json")).get("log") or path
    if not os.path.isfile(path):
        return ""
    with open(path, "rb") as f:
        f.seek(max(0, os.path.getsize(path) - TAIL))
        return f.read().decode("utf-8", "ignore")


class Panel:
    def __init__(self, root):
        import tkinter as tk
        from tkinter import ttk

        self.root, self.shown = root, None
        root.title("NieoPilot")
        root.geometry("760x560")
        self.inst, self.said = tk.StringVar(value="main"), tk.StringVar()
        top = ttk.Frame(root, padding=8)
        top.pack(fill="x")
        for inst, name in NAMES.items():
            ttk.Radiobutton(top, text=name, value=inst, variable=self.inst, command=self.rebuild).pack(side="left", padx=4)
        ttk.Button(top, text="马上停", command=lambda: self.say(stop(self.inst.get(), False))).pack(side="right")
        ttk.Button(top, text="打完这场停", command=lambda: self.say(stop(self.inst.get(), True))).pack(side="right", padx=4)
        ttk.Button(top, text="删停止文件", command=lambda: self.say(clear_stops(self.inst.get()))).pack(side="right")
        self.grid = ttk.Frame(root, padding=8)
        self.grid.pack(fill="x")
        ttk.Label(root, textvariable=self.said, padding=8).pack(fill="x")
        self.text = tk.Text(root, wrap="none", state="disabled", font=("Consolas", 10))
        self.text.pack(fill="both", expand=True, padx=8, pady=8)
        self.rebuild()
        self.refresh()

    def say(self, words: str) -> None:
        self.said.set(words)

    def rebuild(self) -> None:
        """换号时重摆按钮。"""
        from tkinter import ttk

        for w in self.grid.winfo_children():
            w.destroy()
        for i, b in enumerate(buttons(self.inst.get())):
            ttk.Button(self.grid, text=b["名"], command=lambda b=b: self.say(start(self.inst.get(), b))).grid(
                row=i // 5, column=i % 5, padx=4, pady=4, sticky="ew")
        self.say("")

    def refresh(self) -> None:
        inst = self.inst.get()
        tidy(inst)
        now = busy(inst)
        self.root.title(f"NieoPilot · {NAMES[inst]} · {now or '空闲'}")
        text = log_tail(inst)
        if text != self.shown:
            self.shown = text
            self.text.configure(state="normal")
            self.text.delete("1.0", "end")
            self.text.insert("end", text)
            self.text.see("end")
            self.text.configure(state="disabled")
        self.root.after(1000, self.refresh)


def main() -> None:
    import tkinter as tk

    root = tk.Tk()
    Panel(root)
    root.mainloop()


if __name__ == "__main__":
    main()

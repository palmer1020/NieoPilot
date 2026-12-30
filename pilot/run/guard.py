"""守护：排程退了就拉起来；按 Shift+Esc 立刻停下所有模式。

命令行：python -m pilot.run.guard            开着别关，关了它就不再守
       python -m pilot.run.guard stop       和按 Shift+Esc 一样
       python -m pilot.run.guard resume     停下以后，接着跑
"""
import ctypes
import json
import logging
import os
import sys
import threading
import time

from pilot.base import process
from pilot.base.config import DATA_DIR, ROOT
from pilot.base.stop import stop_file

LOGS = os.path.join(ROOT, "logs")
LOCK = os.path.join(LOGS, "guard.lock")
INSTANCES = ("main", "alt", "alt3")
MOD_SHIFT, MOD_NOREPEAT, VK_ESCAPE, WM_HOTKEY = 0x0004, 0x4000, 0x1B, 0x0312
log = logging.getLogger("pilot")


def stop_all() -> None:
    """三个号都立刻停。文件一直留着，运行 resume 才会接着跑。"""
    for inst in INSTANCES:
        with open(stop_file(inst), "w", encoding="utf-8") as f:
            f.write("用户")
    log.info("已让所有模式停下。要接着跑，运行：python -m pilot.run.guard resume")


def resume() -> None:
    for inst in INSTANCES:
        if os.path.exists(stop_file(inst)):
            os.remove(stop_file(inst))
    log.info("停止文件已删，排程会在十几秒内接着跑")


def hotkey_loop() -> None:
    """登记 Shift+Esc，按一次停一次。登记和收消息要在同一个线程里。"""
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    if not user32.RegisterHotKey(None, 1, MOD_SHIFT | MOD_NOREPEAT, VK_ESCAPE):
        log.info("Shift+Esc 登记不上，可能被别的程序占了；要停请运行 python -m pilot.run.guard stop")
        return
    log.info("按 Shift+Esc 可以停下所有模式")
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == WM_HOTKEY:
            stop_all()


def accounts_to_run() -> list:
    """schedule.json 里「自动开的号」。"""
    with open(os.path.join(DATA_DIR, "schedule.json"), encoding="utf-8") as f:
        return json.load(f)["自动开的号"]


class Keeper:
    """看着一个号的排程，没在跑就拉起来。它要是一开就退，就越等越久。"""

    def __init__(self, inst: str):
        self.inst, self.proc, self.wait, self.opened, self.not_before = inst, None, 5, 0.0, 0.0

    def tick(self) -> None:
        if self.proc is not None:
            if self.proc.alive():
                return
            self.wait = 5 if time.time() - self.opened > 600 else min(600, self.wait * 2)
            log.info("%s 的排程退出了（码 %s），%s 秒后再开", self.inst, self.proc.code, self.wait)
            self.proc, self.not_before = None, time.time() + self.wait
        if time.time() >= self.not_before:
            self.proc = process.start(["pilot.run.day_scheduler"], self.inst, os.path.join(LOGS, f"day_scheduler_{self.inst}_err.txt"))
            self.opened = time.time()
            log.info("已开 %s 的排程", self.inst)


def watch() -> None:
    keepers = [Keeper(inst) for inst in accounts_to_run()]
    while True:
        for k in keepers:
            k.tick()
        time.sleep(5)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
    if argv in (["stop"], ["resume"]):
        stop_all() if argv == ["stop"] else resume()
        return 0
    if argv:
        print("用法：python -m pilot.run.guard [stop | resume]")
        return 2
    os.makedirs(LOGS, exist_ok=True)
    if not process.only_one(LOCK):
        log.info("守护已经在跑了")
        return 0
    threading.Thread(target=hotkey_loop, daemon=True).start()
    watch()
    return 0


if __name__ == "__main__":
    sys.exit(main())

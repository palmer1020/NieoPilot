"""大号全天排程：到点做日常、周本，其余时间守双塔、晚上打尼奥。时刻和图号在 pilot/data/schedule.json。

命令行：python -m pilot.run.day_scheduler          一直跑（平时由 pilot.run.guard 拉起来）
       python -m pilot.run.day_scheduler plan     只列出接下来 7 天每个时段跑什么，不碰游戏

- 换模式用软停：等这一场打完再换。临时任务要在尼奥开始前让位。
- 一项失败不挡后面的；做完的记在 logs/day_done，同一个整点只试一次。
- 某个模式一小时里自己退出两次，就改守双塔，到下一个时段再试原来的。
- 玩奖金框开着时什么都不停、不重开，一直等到本人处理完。
- 有 STOP_SUPERVISOR、STOP_SUPERVISOR_main 或 STOP_NIEO 文件时，不开任何东西。
"""
import datetime as dt
import json
import logging
import os
import sys
import time

from pilot.base import online_timer, process
from pilot.base.clock import beijing_now, nier_day
from pilot.base.config import DATA_DIR, ROOT
from pilot.base.stop import soft_stop_file, stop_file
from pilot.base.store import read_json, write_json
from pilot.modes import master_cup, weekly
from pilot.modes.lanlan import day_state, deferred_lanlan_due, mark_day

with open(os.path.join(DATA_DIR, "schedule.json"), encoding="utf-8") as _f:
    PLAN = json.load(_f)

INST = "main"
LOGS = os.path.join(ROOT, "logs")
LOCK = os.path.join(LOGS, "day_scheduler.lock")
STATE = os.path.join(LOGS, "day_scheduler.json")        # 正在跑的那个模式，重启排程后接着管
MINE = "排程"                       # 写在停止文件里，只删自己建的
WILD = "pilot.run.wild"
HOLD, HOLD_END = "等你操作", "玩奖金框没了"      # act/bonus.py 打的两句话
SILENT_S = 600                      # 模式这么久一行日志都没有，算卡死
KILL_S = 120                        # 立刻停以后，再等这么久还不退就强制结束
YIELD_S = 120                       # 临时任务在尼奥开始前多少秒让位
log = logging.getLogger("pilot")


def say(*args) -> None:
    log.info(" ".join(map(str, args)))


# ---------- 该跑什么 ----------

def wild(what: str, home: int) -> tuple:
    return (WILD, what, str(home))


def tower() -> tuple:
    return wild("rare", PLAN["双塔"])


def nieo_time(now) -> bool:
    return PLAN["尼奥"]["开始"] <= now.hour < PLAN["尼奥"]["结束"]


def is_friday(now) -> bool:
    """周五 06 点到周六 06 点。"""
    return nier_day(now).weekday() == 4


def desired(now=None) -> tuple:
    """这个时段平时该跑的命令。"""
    now = now or beijing_now()
    if nieo_time(now):
        return wild("nieo", PLAN["尼奥"]["图"])
    if is_friday(now):
        return wild("rare", PLAN["周五图"][0])
    return wild("rare", PLAN["乌索"]) if online_timer.under_12h() else tower()


def week_window(now) -> bool:
    """能做周本的整点：周六和日常同一批点，周日 0 点到 19 点。"""
    if now.weekday() == 5:
        return now.hour in PLAN["日常点"] + PLAN["补跑点"]
    return now.weekday() == 6 and now.hour <= PLAN["周日周本到几点"]


def jobs(now=None) -> list:
    """现在这个整点要补做的事，按先后排好。"""
    now = now or beijing_now()
    day = nier_day(now)
    d = day_state(day)
    if now.hour in d.get("tried", []):
        return []
    hour = now.hour in PLAN["日常点"] + PLAN["补跑点"]
    return [name for name, due in (
        ("daily", hour and not d.get("daily")),
        ("lanlan", deferred_lanlan_due(now, d)),
        ("weekly", week_window(now) and not weekly.weekly_steps_done()),
        ("peak", hour and PLAN["跑巅峰"] and not d.get("peak")),
        ("cup", cup_due(now, d)),
    ) if due]


def cup_due(now, d) -> bool:
    return week_window(now) and not d.get("cup_giveup") and bool(master_cup.remaining())


def seconds_to_nieo(now=None) -> float:
    """离尼奥开始还有几秒。已经在尼奥时段算 0。"""
    now = now or beijing_now()
    if nieo_time(now):
        return 0.0
    start = now.replace(hour=PLAN["尼奥"]["开始"], minute=0, second=0, microsecond=0)
    if start < now:
        start += dt.timedelta(days=1)
    return (start - now).total_seconds()


# ---------- 停止文件 ----------

def written_by(path: str):
    """谁建的停止文件。没有文件返回 None。"""
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            return f.read().strip()
    except OSError:
        return None


def put(path: str) -> None:
    """建停止文件。别人已经建了就不动它。"""
    if written_by(path) is None:
        with open(path, "w", encoding="utf-8") as f:
            f.write(MINE)


def take_back(*paths) -> None:
    for path in paths:
        if written_by(path) == MINE:
            os.remove(path)


def off() -> str:
    """用户让停着的理由；没有返回空。"""
    for name in ("STOP_SUPERVISOR", f"STOP_SUPERVISOR_{INST}"):
        if os.path.exists(os.path.join(ROOT, name)):
            return name
    path = stop_file(INST)
    return os.path.basename(path) if written_by(path) not in (None, MINE) else ""


# ---------- 正在跑的进程 ----------

class Child:
    def __init__(self, argv, proc, log_path: str):
        self.argv, self.proc, self.log = tuple(map(str, argv)), proc, log_path
        self.t0 = self.changed = time.time()
        self.size, self.tail = -1, b""

    def look(self) -> None:
        """看日志有没有变长。直接打开看长度，Windows 上没关的文件查大小不准。"""
        try:
            with open(self.log, "rb") as f:
                size = f.seek(0, 2)
                f.seek(max(0, size - 65536))
                self.tail = f.read()
        except OSError:
            return
        if size != self.size:
            self.size, self.changed = size, time.time()

    def holding(self) -> bool:
        """玩奖金框正开着，在等本人。"""
        self.look()
        text = self.tail.decode("utf-8", "ignore")
        return text.rfind(HOLD) > text.rfind(HOLD_END)

    def silent_s(self) -> float:
        self.look()
        return time.time() - self.changed


def launch(argv, name: str) -> Child:
    path = os.path.join(LOGS, f"sup_{INST}_{name}_{beijing_now():%m%d_%H%M%S}.txt")
    c = Child(argv, process.start(argv, INST, path), path)
    write_json(STATE, {"argv": list(c.argv), "pid": c.proc.pid, "started": c.proc.started, "log": path})
    say(f"开始 {' '.join(c.argv)}，日志 {os.path.basename(path)}")
    return c


def adopt():
    """排程重启前开的进程还在跑就接着管。"""
    d = read_json(STATE)
    if not d.get("started"):
        return None
    c = Child(d["argv"], process.Proc(d["pid"], d["started"]), d["log"])
    if not c.proc.alive():
        return None
    say(f"接着管正在跑的 {' '.join(c.argv)}")
    return c


def finish(c: Child, hard_at: float = 0.0, stop: bool = True) -> None:
    """等它退出。stop：请它停（软停，打完这一场）。hard_at：到这个时刻还没退就立刻停。

    很久没有日志也算卡死，立刻停。玩奖金框开着时一直等。
    """
    soft, hard, hard_t = soft_stop_file(INST), stop_file(INST), 0.0
    try:
        while c.proc.alive():
            if stop:
                put(soft)
            if c.holding():
                take_back(hard)         # 立刻停会让它从框里退出来，等于绕过去了
                hard_t = 0.0
            elif hard_t:
                if time.time() - hard_t > KILL_S:
                    say("停不下来，强制结束")
                    c.proc.kill()
            elif (hard_at and time.time() >= hard_at) or c.silent_s() > SILENT_S:
                say("到时间了，立刻停" if hard_at and time.time() >= hard_at else "很久没有动静，立刻停")
                put(hard)
                hard_t = time.time()
            time.sleep(2)
    finally:
        take_back(soft, hard)


# ---------- 临时任务 ----------

def run_job(name: str, argv):
    """跑一个临时任务，返回退出码。尼奥开始前让位。"""
    left = seconds_to_nieo() - YIELD_S
    if left < 600:
        say(f"{name}：离尼奥太近，这次不做")
        return None
    c = launch(argv, name)
    finish(c, hard_at=time.time() + left, stop=False)
    say(f"{name} 结束，退出码 {c.proc.code}")
    return c.proc.code


def attempt(todo) -> None:
    """把这个整点该做的做一遍。"""
    now = beijing_now()
    day = nier_day(now)
    mark_day(day, tried=sorted({*day_state(day).get("tried", []), now.hour}))
    say(f"{day} 要做：{' '.join(todo)}")
    for name in todo:
        if off():
            say(f"有 {off()}，后面的先不做")
            return
        if name == "daily":
            if run_job(name, ["pilot.modes.dailies"]) == 0:
                mark_day(day, daily=f"{beijing_now():%m-%d %H:%M}")
        elif name == "lanlan":
            if deferred_lanlan_due():       # 日常里可能刚赢，也可能已经过了 06:00
                run_job(name, ["pilot.modes.lanlan", "deferred"])
        elif name == "weekly":
            run_job(name, ["pilot.modes.weekly", "weekly"])
        elif name == "peak":
            code = run_job(name, ["pilot.modes.peak"])
            if code in (0, 3):              # 3 = 进不去，今天不再试
                mark_day(day, peak="打满" if code == 0 else "进不去")
        elif name == "cup":
            s = int(min(PLAN["大师杯最长秒"], seconds_to_nieo() - YIELD_S - 600))
            if s > 600 and run_job(name, ["pilot.modes.master_cup", "week", s]) == 2:
                mark_day(day, cup_giveup=True)      # 一场没赢，今天不再试


# ---------- 主循环 ----------

class Scheduler:
    def __init__(self):
        self.child = None
        self.planned = None             # 这个时段本来该跑的
        self.fails = []                 # 模式自己退出的时刻
        self.bad = False                # 本来该跑的总出错，先守双塔
        self.not_before = 0.0
        self.said = ""

    def want(self) -> tuple:
        argv = desired()
        if argv != self.planned:
            self.planned, self.bad, self.fails = argv, False, []
        return tower() if self.bad else argv

    def exited(self) -> None:
        """没让它停，它自己退出了。"""
        c, self.child = self.child, None
        now = time.time()
        self.fails = [t for t in self.fails if now - t < 3600] + [now]
        say(f"{' '.join(c.argv)} 自己退出了（码 {c.proc.code}），一小时内第 {len(self.fails)} 次")
        if len(self.fails) >= 2 and c.argv != tower():
            say("改守双塔，到下一个时段再试原来的")
            self.bad, self.fails = True, []
        self.not_before = now + min(1800, 10 * 3 ** len(self.fails))

    def tick(self) -> None:
        why = off()
        if why != self.said:
            say(f"有 {why}，停着" if why else "可以继续了")
            self.said = why
        if why:
            if self.child:
                finish(self.child)
                self.child = None
            return
        if self.child and self.child.holding() and self.child.proc.alive():
            return
        todo = jobs()
        if todo:
            if self.child:
                finish(self.child)
                self.child = None
            attempt(todo)
            return
        want = self.want()
        if self.child and not self.child.proc.alive():
            self.exited()
            return
        if self.child and self.child.argv != want:
            say(f"换成 {' '.join(want)}")
            finish(self.child)
            self.child = None
            self.not_before = 0.0
            want = self.want()              # 等它收尾可能等过了整点，重新算
        elif self.child and want[1] == "nieo" and self.child.silent_s() > SILENT_S:
            finish(self.child)              # 守稀有等刷新时本来就没动静，只看尼奥
            self.exited()
            return
        if not self.child and time.time() >= self.not_before:
            self.child = launch(want, want[1] + want[2])

    def run(self) -> None:
        take_back(soft_stop_file(INST), stop_file(INST))        # 上次没来得及删的
        self.child = adopt()
        if self.child and self.child.argv[0] != WILD:           # 上次的临时任务还没做完
            finish(self.child, hard_at=time.time() + max(0.0, seconds_to_nieo() - YIELD_S), stop=False)
            self.child = None
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("排程出错，继续")
            time.sleep(10)


def show_plan(now=None) -> list:
    """接下来 7 天每个整点跑什么，相同的并在一起。双塔和乌索要看当天在线时长，这里按乌索写。"""
    t = (now or beijing_now()).replace(minute=0, second=0, microsecond=0)
    out = []
    for _ in range(7 * 24):
        home = PLAN["尼奥"]["图"] if nieo_time(t) else PLAN["周五图"][0] if is_friday(t) else None
        what = f"尼奥 {home}" if nieo_time(t) else f"稀有 {home}" if home else f"乌索 {PLAN['乌索']}，在线满 12 小时后双塔 {PLAN['双塔']}"
        if t.hour in PLAN["日常点"] + PLAN["补跑点"]:
            what += "；没做过就先做日常"
        if week_window(t):
            what += "；没做完就先做周本、大师杯"
        if not out or out[-1][1] != what:
            out.append((t, what))
        t += dt.timedelta(hours=1)
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    os.environ["NIEO_INSTANCE"] = INST
    os.makedirs(LOGS, exist_ok=True)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if argv == ["plan"]:
        for t, what in show_plan():
            print(f"周{'一二三四五六日'[t.weekday()]} {t:%m-%d %H:%M} 起  {what}")
        return 0
    if argv:
        print("用法：python -m pilot.run.day_scheduler [plan]")
        return 2
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", handlers=[
        logging.StreamHandler(sys.stdout), logging.FileHandler(os.path.join(LOGS, "day_scheduler_out.txt"), encoding="utf-8")])
    if not process.only_one(LOCK):
        say("排程已经在跑了")
        return 0
    say("排程开始")
    Scheduler().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())

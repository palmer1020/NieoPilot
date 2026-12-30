"""一个号的全天排程：到点做日常、周本，其余时间按时间表跑。时间表在 pilot/data/schedule.json，每个号一份。

命令行：python -m pilot.run.day_scheduler          一直跑（平时由 pilot.run.guard 拉起来）。看 NIEO_INSTANCE 是哪个号，不写是大号
       python -m pilot.run.day_scheduler plan     只列出接下来 7 天每个时段跑什么，不碰游戏

- 换模式用软停：等这一场打完再换。临时任务要在晚上的时段开始前让位。
- 一项失败不挡后面的；做完的记在 logs/day_done，同一个整点只试一次。
- 某个模式一小时里自己退出两次，就先跑「出错改跑」的那个，到下一个时段再试原来的。
- 有 STOP_SUPERVISOR、STOP_SUPERVISOR_<号> 或 STOP_NIEO 文件时，不开任何东西。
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
from pilot.base.stop import instance, soft_stop_file, stop_file
from pilot.base.store import read_json, write_json
from pilot.modes import master_cup, weekly
from pilot.modes.lanlan import day_state, deferred_lanlan_due, mark_day

with open(os.path.join(DATA_DIR, "schedule.json"), encoding="utf-8") as _f:
    _ALL = json.load(_f)

INST = instance()
PLAN = _ALL[INST]
COMMANDS = _ALL["命令"]
LOGS = os.path.join(ROOT, "logs")
LOCK = os.path.join(LOGS, f"day_scheduler_{INST}.lock")
STATE = os.path.join(LOGS, f"day_scheduler_{INST}.json")    # 正在跑的那个，重启排程后接着管
MINE = "排程"                       # 写在停止文件里，只删自己建的
HOLD, HOLD_END = "等你操作", "玩奖金框没了"
SILENT_S = 600                      # 模式这么久一行日志都没有，算卡死
WATCHED = ("尼奥", "资源图")        # 这么久没入战就重开的。稀有要等刷新，不看
NO_BATTLE_S, LOGIN_S = 120, 300     # 上一场打完起算；刚开或刚刷新要先登录、走路，多给一些
BUSY = ("入战成功", "放生、买牌、扭蛋", "孵化/元神到点 → 刷新重来", HOLD)      # 日志里最后是这些，就是正在打或在做别的，不算
BATTLE_OVER, RELOGIN = ("打完，",), ("刷新重来", "放生→买牌→扭蛋：", HOLD_END)
CUP_STOP = (5, 50)                  # 06:00 要换天重登，之前开打的大师杯到这时停在两场之间
KILL_S = 120                        # 立刻停以后，再等这么久还不退就强制结束
YIELD_S = 120                       # 临时任务在让位点前多少秒停下
log = logging.getLogger("pilot")


def say(*args) -> None:
    log.info(" ".join(map(str, args)))


# ---------- 该跑什么 ----------

def fits(row, now) -> bool:
    """时间表里的这一条现在合不合得上。"""
    return (row.get("从", 0) <= now.hour < row.get("到", 24)
            and row.get("周几") in (None, nier_day(now).isoweekday())
            and (not row.get("在线不满12小时") or online_timer.under_12h()))


def desired(now=None, done=()):
    """这个时段平时该跑哪一个（「命令」里的名字）。done：今天已经做完的。都不合适返回 None。"""
    now = now or beijing_now()
    return next((row["跑"] for row in PLAN["时段"]
                 if COMMANDS.get(row["跑"]) and row["跑"] not in done and fits(row, now)), None)


def once_a_day(name) -> bool:
    return any(row["跑"] == name and row.get("做完就换") for row in PLAN["时段"])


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
        *sorted((("peak", hour and PLAN["跑巅峰"] and not d.get("peak")), ("cup", cup_due(now, d))),
                key=lambda x: x[0] == ("cup" if now.hour >= 6 else "peak")),       # 06 点前大师杯先，之后巅峰先
    ) if due]


def cup_due(now, d) -> bool:
    return week_window(now) and not d.get("cup_giveup") and bool(master_cup.remaining())


def cup_seconds(now=None) -> int:
    """大师杯这次最多打几秒。"""
    now = now or beijing_now()
    s = min(PLAN["大师杯最长秒"], seconds_left(now) - YIELD_S - 600)
    if now.hour < 6:
        s = min(s, (now.replace(hour=CUP_STOP[0], minute=CUP_STOP[1], second=0) - now).total_seconds())
    return int(s)


def seconds_left(now=None) -> float:
    """离临时任务让位还有几秒。让位点以后到半夜都算 0。"""
    now = now or beijing_now()
    end = now.replace(hour=PLAN["临时任务让位"], minute=0, second=0, microsecond=0)
    return max(0.0, (end - now).total_seconds())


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
    def __init__(self, name: str, proc, log_path: str):
        self.name, self.proc, self.log = name, proc, log_path
        self.t0 = self.changed = time.time()
        self.size, self.tail = -1, b""
        self.mark, self.idle_from, self.fought = 0, self.t0 + LOGIN_S - NO_BATTLE_S, False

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
        self.look()
        text = self.tail.decode("utf-8", "ignore")
        return text.rfind(HOLD) > text.rfind(HOLD_END)

    def no_battle_s(self) -> float:
        """多久没入战了。正在打、在做别的正事时是 0。"""
        self.look()
        base = self.size - len(self.tail)
        seen = [(base + self.tail.rfind(w.encode()) + len(w.encode()), kind)
                for kind, words in enumerate((RELOGIN, BATTLE_OVER, BUSY)) for w in words if w.encode() in self.tail]
        at, kind = max(seen, default=(0, 0))
        if at > self.mark:
            self.mark = at
            self.fought = self.fought or BUSY[0].encode() in self.tail
            now = time.time()
            self.idle_from = (now + LOGIN_S - NO_BATTLE_S, now, None)[kind]
        return 0.0 if self.idle_from is None else time.time() - self.idle_from

    def silent_s(self) -> float:
        self.look()
        return time.time() - self.changed


def launch(name: str, argv) -> Child:
    path = os.path.join(LOGS, f"sup_{INST}_{name}_{beijing_now():%m%d_%H%M%S}.txt")
    c = Child(name, process.start(argv, INST, path), path)
    write_json(STATE, {"name": name, "pid": c.proc.pid, "started": c.proc.started, "log": path})
    say(f"开始 {name}，日志 {os.path.basename(path)}")
    return c


def adopt():
    """排程重启前开的进程还在跑就接着管。"""
    d = read_json(STATE)
    if not d.get("started"):
        return None
    c = Child(d["name"], process.Proc(d["pid"], d["started"]), d["log"])
    if not c.proc.alive():
        return None
    say(f"接着管正在跑的 {c.name}")
    return c


def finish(c: Child, hard_at: float = 0.0, stop: bool = True) -> None:
    """等它退出。stop：请它停（软停，打完这一场）。hard_at：到这个时刻还没退就立刻停。

    很久没有日志也算卡死，立刻停。
    """
    soft, hard, hard_t = soft_stop_file(INST), stop_file(INST), 0.0
    try:
        while c.proc.alive():
            if stop:
                put(soft)
            if c.holding():
                take_back(hard)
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
    """跑一个临时任务，返回退出码。到让位点就停。"""
    left = seconds_left() - YIELD_S
    if left < 600:
        say(f"{name}：离晚上的时段太近，这次不做")
        return None
    c = launch(name, argv)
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
            s = cup_seconds()
            if s > 600 and run_job(name, ["pilot.modes.master_cup", "week", s]) == 2:
                mark_day(day, cup_giveup=True)      # 一场没赢，今天不再试


# ---------- 主循环 ----------

class Scheduler:
    def __init__(self):
        self.child = None
        self.planned = None             # 这个时段本来该跑的
        self.fails = []                 # 模式自己退出的时刻
        self.bad = False                # 本来该跑的总出错，先跑「出错改跑」
        self.not_before = 0.0
        self.said = ""

    def want(self):
        name = desired(done=day_state(nier_day(beijing_now())).get("finished", []))
        if name != self.planned:
            self.planned, self.bad, self.fails = name, False, []
        return PLAN["出错改跑"] if self.bad else name

    def exited(self) -> None:
        """没让它停，它自己退出了。"""
        c, self.child = self.child, None
        now = time.time()
        if c.proc.code == 0 and once_a_day(c.name):
            day = nier_day(beijing_now())
            mark_day(day, finished=[*day_state(day).get("finished", []), c.name])
            say(f"{c.name} 今天做完了")
            return
        self.fails = [t for t in self.fails if now - t < 3600] + [now]
        say(f"{c.name} 自己退出了（码 {c.proc.code}），一小时内第 {len(self.fails)} 次")
        if len(self.fails) >= 2 and c.name != PLAN["出错改跑"]:
            say(f"先改跑{PLAN['出错改跑']}，到下一个时段再试原来的")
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
        if self.child and self.child.name != want:
            say(f"换成 {want or '不跑'}")
            finish(self.child)
            self.child = None
            self.not_before = 0.0
            want = self.want()              # 等它收尾可能等过了整点，重新算
        elif self.child and want in WATCHED and (self.child.no_battle_s() > NO_BATTLE_S
                                                 or self.child.silent_s() > SILENT_S):
            say(f"{want} {NO_BATTLE_S} 秒没入战，重开")
            finish(self.child)
            if self.child.fought:
                self.child = None           # 打着打着断的，直接重开
            else:
                self.exited()               # 开了一场都没打成，算出错
            return
        if want and not self.child and time.time() >= self.not_before:
            self.child = launch(want, COMMANDS[want])

    def run(self) -> None:
        take_back(soft_stop_file(INST), stop_file(INST))        # 上次没来得及删的
        self.child = adopt()
        if self.child and self.child.name not in COMMANDS:           # 上次的临时任务还没做完
            finish(self.child, hard_at=time.time() + max(0.0, seconds_left() - YIELD_S), stop=False)
            self.child = None
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("排程出错，继续")
            time.sleep(10)


def show_plan(now=None) -> list:
    """接下来 7 天每个整点跑什么，相同的并在一起。"""
    t = (now or beijing_now()).replace(minute=0, second=0, microsecond=0)
    out = []
    for _ in range(7 * 24):
        rows = []
        for row in PLAN["时段"]:
            if not COMMANDS.get(row["跑"]) or not fits({**row, "在线不满12小时": False}, t):
                continue
            rows.append(row["跑"])
            if not row.get("在线不满12小时") and not row.get("做完就换"):
                break
        what = "，之后".join(rows) or "不跑"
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
        logging.StreamHandler(sys.stdout), logging.FileHandler(os.path.join(LOGS, f"day_scheduler_{INST}.txt"), encoding="utf-8")])
    if not process.only_one(LOCK):
        say("排程已经在跑了")
        return 0
    say(f"排程开始（{INST}）")
    Scheduler().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())

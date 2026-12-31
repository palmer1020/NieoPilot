"""排程和守护：什么时刻跑什么、怎么换、什么时候不许停。不开真进程。"""
import datetime as dt

import pytest

from pilot.base import process
from pilot.base.clock import BEIJING
from pilot.modes import lanlan
from pilot.run import day_scheduler as S
from pilot.run import guard


def at(day, hour, minute=0):
    return dt.datetime(2027, 1, day, hour, minute, tzinfo=BEIJING)      # 2027-01-01 是周五


class FakeProc:
    pid, started = 1, 1.0

    def __init__(self, code=None, lives=None):
        self.code, self.lives, self.killed = code, lives, False

    def alive(self):
        if self.lives:
            self.lives -= 1
        return self.code is None and self.lives != 0

    def kill(self):
        self.killed, self.lives = True, 0


@pytest.fixture
def world(monkeypatch, tmp_path):
    """现在几点、日志和停止文件放哪、开了哪些命令。"""
    class W:
        now, t, runs, codes = at(5, 10), 1000.0, [], {}
        left = {"weekly": False, "cup": {}}
    w = W()
    w.runs, w.root = [], tmp_path
    monkeypatch.setattr(S, "ROOT", str(tmp_path))
    monkeypatch.setattr(S, "LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(S, "STATE", str(tmp_path / "logs" / "state.json"))
    monkeypatch.setattr(lanlan, "DAY_DONE_DIR", str(tmp_path / "day"))
    monkeypatch.setattr(lanlan, "instance", lambda: "main")
    monkeypatch.setattr(S, "stop_file", lambda inst: str(tmp_path / "STOP_NIEO"))
    monkeypatch.setattr(S, "soft_stop_file", lambda inst: str(tmp_path / "SOFT"))
    monkeypatch.setattr(S, "beijing_now", lambda: w.now)
    monkeypatch.setattr(lanlan, "beijing_now", lambda: w.now)
    monkeypatch.setattr(S.online_timer, "under_12h", lambda: False)
    monkeypatch.setattr(S.weekly, "weekly_steps_done", lambda: not w.left["weekly"])
    monkeypatch.setattr(S.master_cup, "remaining", lambda: w.left["cup"])

    def sleep(s):
        w.t += s
    monkeypatch.setattr(S.time, "time", lambda: w.t)
    monkeypatch.setattr(S.time, "sleep", sleep)

    def start(argv, inst, log):
        w.runs.append(" ".join(map(str, argv)))
        (tmp_path / "logs").mkdir(exist_ok=True)
        open(log, "w").close()
        wild = argv[0].startswith(("pilot.run", "x."))
        return FakeProc(None if wild else w.codes.get(argv[0].split(".")[-1], 0))
    monkeypatch.setattr(S.process, "start", start)
    return w


@pytest.mark.parametrize("now, want", [
    (at(5, 10), "双塔"), (at(5, 20), "伊特"), (at(5, 21), "尼奥"), (at(6, 0), "双塔"),
    (at(1, 5), "双塔"), (at(1, 6), "埃尔特"), (at(1, 21), "尼奥"), (at(2, 5), "埃尔特"), (at(2, 6), "双塔"), (at(2, 18), "双塔"), (at(3, 6), "双塔"),
])
def test_what_to_run(world, now, want):
    assert S.desired(now) == want


def test_ite_finished_early_goes_to_nieo(world):
    """伊特提前退出，剩下的时间跑尼奥。"""
    assert S.desired(at(5, 20), done=("伊特",)) == "尼奥"


def test_wusuo_while_income(world, monkeypatch):
    monkeypatch.setattr(S.online_timer, "under_12h", lambda: True)
    assert S.desired(at(5, 10)) == "乌索"


@pytest.fixture
def alt(world, monkeypatch):
    """小号，伊特、学习力、病态的命令都有了。"""
    monkeypatch.setattr(S, "PLAN", S._ALL["alt"])
    monkeypatch.setattr(S, "COMMANDS", {**S._ALL["命令"], "伊特": ["x.ite"], "病态": ["x.exp"], "学习力": ["x.ev"]})
    return world


def test_alt_day(alt):
    assert [S.desired(at(5, h)) for h in (3, 6, 17, 18, 20, 21)] == ["学习力", "病态", "病态", "学习力", "伊特", "学习力"]
    assert S.jobs(at(2, 6)) == []


def test_missing_command_is_skipped(world, monkeypatch):
    monkeypatch.setattr(S, "PLAN", S._ALL["alt"])
    monkeypatch.setattr(S, "COMMANDS", {**S._ALL["命令"], "伊特": None, "病态": None, "学习力": None})
    assert S.desired(at(5, 20)) == "双塔"


def test_finished_for_today_moves_on(alt):
    s = S.Scheduler()
    s.tick()
    s.child.proc.code = 0
    s.tick()
    s.tick()
    assert alt.runs == ["x.exp", "x.ev"]
    alt.now = at(6, 6)                      # 新的一天再做
    s.child.proc.lives = 2
    s.tick()
    assert alt.runs[-1] == "x.exp"


def test_every_row_is_known():
    for inst in ("main", "alt"):
        rows = S._ALL[inst]["时段"]
        assert {r["跑"] for r in rows} <= set(S._ALL["命令"])
        assert S._ALL["命令"][S._ALL[inst]["出错改跑"]]
        assert all(set(r) <= {"从", "到", "周几", "在线不满12小时", "跑", "做完就换"} for r in rows)


def test_jobs_by_hour(world):
    world.left = {"weekly": True, "cup": {"水系": 3}}
    assert S.jobs(at(5, 6)) == ["daily"]
    assert S.jobs(at(5, 9)) == []
    assert S.jobs(at(2, 6)) == ["daily", "weekly", "cup"]
    assert S.jobs(at(3, 1)) == ["daily", "lanlan", "weekly", "cup"]
    assert S.jobs(at(3, 12)) == ["weekly", "cup"]
    assert S.jobs(at(3, 20)) == []
    S.mark_day(dt.date(2027, 1, 5), daily="x")
    assert S.jobs(at(6, 3)) == []                   # 凌晨还算前一天


def test_failed_daily_does_not_block_weekly(world):
    world.now, world.left, world.codes = at(2, 6), {"weekly": True, "cup": {"水系": 1}}, {"dailies": 1, "master_cup": 2}
    S.Scheduler().tick()
    assert [r.split()[0].split(".")[-1] for r in world.runs] == ["dailies", "weekly", "master_cup"]
    d = S.day_state(dt.date(2027, 1, 2))
    assert "daily" not in d and d["cup_giveup"] and d["tried"] == [6]
    assert S.jobs() == []                           # 同一个整点不再试
    assert "cup" not in S.jobs(at(2, 7))            # 大师杯今天放弃了


def test_job_yields_to_nieo(world):
    world.now = at(3, 19, 50)
    assert S.run_job("weekly", ["pilot.modes.weekly"]) is None and world.runs == []


def test_switch_waits_for_soft_stop(world):
    s = S.Scheduler()
    s.tick()
    s.child.proc.lives = 4
    world.now = at(5, 21)
    s.tick()
    assert [r.split(" ", 1)[1] for r in world.runs] == ["rare 320", "nieo 10"]
    assert not (world.root / "SOFT").exists()


def test_falls_back_to_tower_until_next_slot(world):
    world.now = at(5, 21)
    s = S.Scheduler()
    for _ in range(2):
        s.tick()
        s.child.proc.code = 0
        s.tick()
        world.t += 100
    s.tick()
    assert s.child.name == "双塔"
    world.now = at(6, 9)
    s.tick()
    world.now = at(6, 21)
    s.child.proc.lives = 2
    s.tick()
    assert s.child.name == "尼奥"


def test_tower_restart_backs_off(world):
    s = S.Scheduler()
    s.tick()
    s.child.proc.code = 1
    s.tick()
    s.tick()
    assert len(world.runs) == 1
    world.t += 31
    s.tick()
    assert len(world.runs) == 2


def hold(world, s, text="大号玩奖金，等你操作（x）\n"):
    with open(s.child.log, "w", encoding="utf-8") as f:
        f.write(text)


def test_never_touches_a_mode_that_waits_for_the_person(world):
    s = S.Scheduler()
    s.tick()
    hold(world, s)
    world.now = at(5, 20)
    world.t += 5000
    s.tick()
    assert len(world.runs) == 1 and not (world.root / "SOFT").exists()
    hold(world, s, "大号玩奖金，等你操作（x）\n大号玩奖金框没了，接着跑\n")
    s.child.proc.lives = 2
    s.tick()
    assert len(world.runs) == 2


def test_hold_blocks_hard_stop(world):
    """临时任务到点了，但框还开着：不建立刻停的文件，也不强制结束。"""
    s = S.Scheduler()
    s.tick()
    hold(world, s)
    c = s.child
    c.proc.lives = 400
    S.finish(c, hard_at=world.t + 10, stop=False)
    assert not c.proc.killed and not (world.root / "STOP_NIEO").exists()


def test_stuck_child_is_ended(world):
    s = S.Scheduler()
    s.tick()
    c = s.child
    S.finish(c)
    assert c.proc.killed
    assert not (world.root / "STOP_NIEO").exists() and not (world.root / "SOFT").exists()


@pytest.mark.parametrize("name", ["STOP_SUPERVISOR", "STOP_SUPERVISOR_main", "STOP_NIEO"])
def test_user_stop_is_respected(world, name):
    s = S.Scheduler()
    s.tick()
    s.child.proc.lives = 2
    (world.root / name).write_text("")
    s.tick()
    s.tick()
    assert s.child is None and len(world.runs) == 1 and (world.root / name).exists()
    (world.root / name).unlink()
    s.tick()
    assert len(world.runs) == 2


def test_weekly_done_when_release_is_locked(monkeypatch):
    from pilot.modes import release, weekly
    monkeypatch.setattr(weekly, "week_done", lambda key=None: {k: True for k in weekly.STEP_NAMES if k != "放生"})
    monkeypatch.setattr(release, "release_off", lambda release=None: True)
    assert weekly.weekly_steps_done()
    monkeypatch.setattr(release, "release_off", lambda release=None: False)
    assert not weekly.weekly_steps_done()


def test_guard_stop_and_resume(monkeypatch, tmp_path):
    monkeypatch.setattr(guard, "stop_file", lambda inst: str(tmp_path / f"STOP_{inst}"))
    guard.stop_all()
    assert len(list(tmp_path.iterdir())) == 3
    guard.resume()
    assert not list(tmp_path.iterdir())


def test_only_one(monkeypatch, tmp_path):
    lock = str(tmp_path / "x.lock")
    monkeypatch.setattr(process, "started_at", lambda pid: 5.0)
    assert process.only_one(lock)
    process.write_json(lock, {"pid": 99999999, "started": 5.0})
    assert not process.only_one(lock)
    process.write_json(lock, {"pid": 99999999, "started": 4.0})     # 进程号被别人用了
    assert process.only_one(lock)


def test_real_child_process(tmp_path):
    log = tmp_path / "a" / "log.txt"
    p = process.start(["this"], "main", str(log))
    p.popen.wait(20)
    assert not p.alive() and p.code == 0 and "Zen" in log.read_text()


def test_guard_waits_longer_when_it_keeps_dying(monkeypatch):
    t, starts = [1000.0], []
    monkeypatch.setattr(guard.time, "time", lambda: t[0])
    monkeypatch.setattr(guard.process, "start", lambda argv, inst, log: starts.append((t[0], inst)) or FakeProc(1))
    k = guard.Keeper("main")
    for _ in range(100):
        k.tick()
        t[0] += 1
    assert [round(b[0] - a[0]) for a, b in zip(starts, starts[1:])][:3] == [11, 21, 41]
    assert guard.accounts_to_run() == ["main"]


def write(world, s, text):
    with open(s.child.log, "a", encoding="utf-8") as f:
        f.write(text)
    s.tick()


def test_nieo_restarts_after_two_minutes_without_battle(world):
    """从上一场打完起算；正在打、刚刷新都不算。"""
    world.now = at(5, 21)
    s = S.Scheduler()
    s.tick()
    first = s.child
    world.t += 200
    write(world, s, "map10 入战成功\n")
    world.t += 400                          # 一场打了很久
    write(world, s, "扔黄胶囊\n")
    assert s.child is first
    write(world, s, "打完，30 回合\n")
    world.t += 100
    write(world, s, "map10 没刷出可点的毛球\n")       # 日志有动静也不算入战
    assert s.child is first
    first.proc.lives = 2
    world.t += 30
    s.tick()
    assert s.child is None and s.fails == []
    s.tick()
    assert s.child.name == "尼奥" and s.child is not first


def test_relogin_gets_more_time(world):
    world.now = at(5, 21)
    s = S.Scheduler()
    s.tick()
    first = s.child
    write(world, s, "连续 3 次进不了战斗 → 刷新重来\n")
    world.t += 250
    s.tick()
    assert s.child is first
    write(world, s, "孵化/元神到点 → 刷新重来\n")
    world.t += 500
    s.tick()
    assert s.child is first


def test_rare_is_not_watched(world):
    s = S.Scheduler()
    s.tick()
    world.t += 5000
    s.tick()
    assert len(world.runs) == 1


def test_cup_before_six_stops_at_ten_to(world):
    assert S.cup_seconds(at(2, 5, 0)) == 3000
    assert S.cup_seconds(at(2, 5, 45)) == 300
    assert S.cup_seconds(at(2, 6)) == S.PLAN["大师杯最长秒"]

"""元神和孵化的计时：时长、周重置、周末尾、失败退让、做的顺序。时间全是假的。"""
import datetime as dt

import pytest

from pilot.base.clock import BEIJING
from pilot.modes import base_home, shared, timers as T

H = 3600


def at(day, hour, minute=0):
    """2026 年 3 月的北京时间；3 月 2 日是周一。"""
    return dt.datetime(2026, 3, day, hour, minute, tzinfo=BEIJING).timestamp()


@pytest.fixture
def now(monkeypatch, tmp_path):
    clock = type("Clock", (), {"t": at(4, 12)})()
    monkeypatch.setattr(T, "time", type("T", (), {"time": staticmethod(lambda: clock.t)}))
    monkeypatch.setattr(T, "_path", lambda: str(tmp_path / "timers.json"))
    monkeypatch.setattr(T, "instance", lambda: "main")
    return clock


def test_duration_grows_then_caps():
    assert [T.ys_duration(n) / H for n in (0, 1, 2, 7, 20)] == [0.5, 2, 3.5, 11, 11]


def test_count_resets_monday_six(now):
    now.t = at(8, 12)
    T.ys_started()
    now.t = at(9, 5, 59)
    assert T.ys_n() == 1
    now.t = at(9, 6)
    assert T.ys_n() == 0


def test_start_records_this_runs_length(now):
    T.ys_started()
    assert T.load()["ys_dur"] == 0.5 * H
    now.t += H
    T.stamp("ys_claim")
    now.t += 60
    T.ys_started()
    d = T.load()
    assert (d["ys_n"], d["ys_dur"]) == (2, 2 * H)
    assert not T.ys_due(now=now.t + 2 * H - 1)
    assert T.ys_due(now=now.t + 2 * H)


def test_week_tail_waits_for_monday(now):
    T.save({"ys_week": T.week_start(at(8, 12)), "ys_n": 7})     # 下一次 11 小时
    assert T.ys_due(now=at(8, 19, 30))          # 正好 06:30 完成
    assert not T.ys_due(now=at(8, 19, 31))
    assert T.ys_due(now=at(9, 6))


def test_running_one_is_claimed_even_in_week_tail(now):
    T.save({"ys_week": T.week_start(at(8, 12)), "ys_n": 8, "ys_start": at(8, 12), "ys_dur": 11 * H})
    assert T.ys_due(now=at(8, 23))


def test_hatch_due(now):
    assert T.hatch_due()                        # 没记过，要去看
    T.stamp("hatch_start")
    assert not T.hatch_due(now=now.t + 20 * H - 1)
    assert T.hatch_due(now=now.t + 20 * H)
    T.save({**T.load(), "hatch_check": True})
    assert T.hatch_due()


def test_claimed_but_not_restarted_is_due(now):
    T.stamp("hatch_start")
    now.t += 20 * H
    T.stamp("hatch_claim")
    assert T.hatch_due()


def test_only_main_account(now, monkeypatch):
    assert T.due() == ["元神", "孵化"]
    monkeypatch.setattr(T, "instance", lambda: "other")
    assert T.due() == []


def test_trigger_backs_off(now):
    assert T.trigger_now(at(4, 7, 59)) and T.trigger_now(at(4, 12)) and T.trigger_now(at(4, 21))
    assert T.trigger_now(at(4, 8)) == [] and T.trigger_now(at(4, 11, 59)) == []
    for _ in range(3):
        T.note_fail("hatch", "x", lambda *a: None)
    assert T.trigger_now(at(4, 13)) == ["元神"]
    assert "孵化" in T.due()                    # 顺带的时候还是会试
    T.stamp("hatch_start")
    assert "fail_hatch" not in T.load()


def test_pink_never_negative(now):
    T.pink_add(2)
    T.pink_add(-5)
    assert T.pink_count() == 0
    T.pink_set(3)
    T.pink_pending_add(1)
    assert (T.pink_count(), T.pink_pending()) == (3, 1)


@pytest.fixture
def world(now, monkeypatch):
    """记下 run_if_due 按什么顺序做了什么。"""
    log, res = [], {"base": True, "ys": True, "hatch": True, "bag2": True}

    def step(name, stamp=None):
        def f(**kw):
            log.append((name, kw) if kw else name)
            if res[name] and stamp:
                stamp()
            return res[name]
        return f

    def prep(bag=1, **kw):
        assert "follow" not in kw           # 跟随登录时设过
        log.append(f"背包{bag}")
        return res["bag2"] if bag == 2 else True

    monkeypatch.setattr(base_home, "a_base", step("base"))
    monkeypatch.setattr(base_home, "a_yuanshen", step("ys", T.ys_started))
    monkeypatch.setattr(base_home, "a_hatch", step("hatch", lambda: T.stamp("hatch_start")))
    monkeypatch.setitem(vars(shared), "prep_pets", prep)
    monkeypatch.setitem(vars(shared), "say", lambda *a: None)
    return log, res


def test_order_yuanshen_then_bag2_then_hatch(world):
    log, _ = world
    assert T.run_if_due()
    assert log == ["base", ("ys", {"refresh": False}), "base", "背包2", ("hatch", {"breed": None}), "背包1"]
    log.clear()
    assert T.run_if_due() and log == []


def test_yuanshen_failure_does_not_stop_hatch(world):
    log, res = world
    res["ys"] = False
    assert not T.run_if_due(breed=False)
    assert ("hatch", {"breed": False}) in log
    assert T.load()["fail_ys"] == 1 and "fail_hatch" not in T.load()


def test_no_bag2_no_hatch_but_back_to_bag1(world):
    log, res = world
    res["bag2"] = False
    assert not T.run_if_due()
    assert not any(e[0] == "hatch" for e in log) and log[-1] == "背包1"


def test_base_failure_does_nothing_else(world):
    log, res = world
    res["base"] = False
    assert not T.run_if_due()
    assert log == ["base"] and T.load()["fail_ys"] == 1

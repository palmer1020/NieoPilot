"""尼奥统计、周六资源轮换、找刷新点。"""
import collections
import datetime as dt
import types

import numpy as np
import pytest

from pilot.base import accounts, clock
from pilot.modes import find_spots as FS
from pilot.modes import nieo_stats as ST
from pilot.modes import resource as R
from pilot.modes import wild_maps as W
from pilot.see.colors import PAL


def at(h, m=0, day=30):
    return dt.datetime(2026, 12, day, h, m, tzinfo=clock.BEIJING)


@pytest.fixture
def now(monkeypatch, tmp_path):
    n = {"t": at(20)}
    monkeypatch.setattr(clock, "beijing_now", lambda: n["t"])
    monkeypatch.setattr(accounts, "LOGS_DIR", str(tmp_path))
    monkeypatch.setenv("NIEO_INSTANCE", "main")
    return n


def fight(enemy, outcome, **used):
    return types.SimpleNamespace(enemy=enemy, plan="x", outcome=outcome, used=collections.Counter(used))


def test_four_kinds_counted_apart(now, tmp_path):
    ST.record("nieo", 10, fight("青", "抓到了", 黄=4))
    ST.record("nieo", 10, fight("青", "抓到了", 黄=2, 橙=3))
    ST.record("nieo", 10, fight("粉", "逃了", 橙=5))
    ST.record("nieo", 10, fight("橄榄", "抓到了", 橙=1))
    ST.record("rare", 320, fight("蓝绿", "抓到了", 橙=1))       # 稀有模式不算
    ST.record("ite", 414, fight("黄", "抓到了", 橙=1))
    now["t"] = at(0, 5, 31)                                    # 过了零点还算这一晚
    ST.record("nieo", 10, fight("紫", "逃了"))
    now["t"] = at(15)
    ST.record("nieo", 11, fight("紫", "击败"))                  # 白天刷资源不算
    text = ST.report("1230", "main").splitlines()
    assert text[0] == "尼奥(416)：遇到 2、抓到 2、其他 {}、胶囊 {'黄': 6, '橙': 3}、每只橙 平均 1.5 最少 0 最多 3 明细 [0, 3]"
    assert [t.split("：")[0] for t in text] == ["尼奥(416)", "闪光皮皮(164)", "尼尔(77)", "普通"]
    assert "遇到 1、抓到 0、其他 {'逃了': 1}" in text[2] and "遇到 1" in text[3]
    assert (tmp_path / "nieo_stats_main_1230.txt").exists() and (tmp_path / "nieo_stats_main_1230.json").exists()


def test_no_record_no_report(now, tmp_path):
    assert ST.report() == "" and not list(tmp_path.iterdir())


def test_resource_maps_skip_those_without_points():
    maps = R.resource_maps()
    assert 43 not in maps and maps == [11, 30, 15, 10]
    assert all(W.route(m) for m in maps)


def test_new_map_every_two_hours():
    maps = [11, 30, 15, 10]
    assert R.slot(at(6, 30), maps) == (10, at(8)) and R.slot(at(7, 59), maps) == (10, at(8))
    assert R.slot(at(8), maps) == (11, at(10))
    assert R.slot(at(17, 59), maps) == (11, at(18))


def run_day(monkeypatch, now, start, bad=()):
    runs = []

    def run_home(lp, home, max_s, prepare):
        assert prepare is (not runs)         # 只有第一张图开局刷新登录
        runs.append((now["t"].hour, home))
        now["t"] += dt.timedelta(seconds=30 if home in bad else max_s)

    monkeypatch.setattr(R, "run_home", run_home)
    monkeypatch.setattr(R, "under_12h", lambda: True)
    monkeypatch.setattr("time.time", lambda: now["t"].timestamp())
    now["t"] = start
    lp = types.SimpleNamespace(say=lambda *a: None, soft_stopped=lambda: False, out_of_capsules=False, stats={}, until=0.0)
    R.run_resource(lp)
    return runs


def test_whole_saturday(monkeypatch, now):
    assert run_day(monkeypatch, now, at(6)) == [(6, 10), (8, 11), (10, 30), (12, 15), (14, 10), (16, 11)]
    assert now["t"] == at(18)


def test_broken_map_is_dropped(monkeypatch, now):
    runs = run_day(monkeypatch, now, at(6), bad=(10,))
    assert [m for _, m in runs].count(10) == 1 and now["t"] == at(18)


def test_all_maps_broken_ends(monkeypatch, now):
    assert len(run_day(monkeypatch, now, at(6), bad=(10, 11, 15, 30))) == 4


def test_find_new_balls_and_merge():
    base = np.full((700, 1200, 3), 160, np.int32)
    base[300:320, 900:920] = PAL["紫"]              # 本来就在的不算
    a = base.copy()
    for x, y in ((300, 400), (600, 200)):
        a[y - 10:y + 10, x - 10:x + 10] = PAL["紫"]
    a[490:510, 790:810] = PAL["红"]
    got = sorted(FS.new_balls(a, base), key=lambda b: b[1])
    assert [(c, round(x, -1), round(y, -1)) for c, x, y in got] == [("紫", 300, 400), ("紫", 600, 200), ("红", 800, 500)]
    spots = []
    FS.add(spots, "紫", 300, 400)
    FS.add(spots, "红", 310, 404)
    FS.add(spots, "紫", 600, 200)
    assert spots[0] == {"x": 305, "y": 402, "次数": 2, "颜色": {"紫": 1, "红": 1}} and len(spots) == 2

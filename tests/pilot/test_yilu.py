"""依卢：抓完的分支、放生核对、开关关掉时仍做岚岚准备。"""
import datetime as dt
from types import SimpleNamespace

import pytest

from pilot.base.clock import BEIJING
from pilot.modes import dailies, lanlan, release, shared, yilu

from test_release import Storage, pressed

YL = ("蓝绿", 219)
NOW = dt.datetime(2026, 12, 24, 9, 0, tzinfo=BEIJING)


@pytest.fixture
def prep(monkeypatch):
    calls = []
    monkeypatch.setattr(dailies, "prep", lambda **kw: calls.append(kw) or True)
    monkeypatch.setattr(lanlan, "lanlan_prep_key", lambda now=None: "岚岚")
    monkeypatch.setattr(yilu, "beijing_now", lambda: NOW)
    monkeypatch.setitem(dailies.BAG, "ready", None)
    return calls


def test_dates():
    assert yilu.today_dates(NOW) == {"20261224"}
    late = dt.datetime(2026, 12, 25, 1, 0, tzinfo=BEIJING)
    assert yilu.today_dates(late) == {"20261224", "20261225"}


def test_crop_ids_exclude_own_pets():
    assert 219 in yilu.crop_ids() and 270 not in yilu.crop_ids()


def test_default_only_looks(monkeypatch, prep):
    st = Storage(monkeypatch, [YL, YL])
    assert yilu.a_yilu_release()
    assert yilu.release_today_yilu()
    assert not pressed(st)


def test_real_releases_only_first(monkeypatch, prep):
    st = Storage(monkeypatch, [YL, YL])
    assert yilu.release_today_yilu(dry=False)
    assert st.pets == [YL]


@pytest.mark.parametrize("pets, date", [
    ([("蓝绿", 270)], "20261224"),          # 我方精灵
    ([("蓝绿", 102)], "20261224"),          # 别的蓝绿精灵
    ([("灰", 219)], "20261224"),            # 颜色不对
    ([YL], "20261223"),                     # 昨天的
    ([YL], None),                           # 日期读不出
    ([("灰", 1), YL], "20261224"),          # 不在第 1 格
])
def test_any_mismatch_refuses(monkeypatch, prep, pets, date):
    st = Storage(monkeypatch, pets)
    st.dates = date
    assert not yilu.release_today_yilu(dry=False)
    assert not pressed(st)
    assert yilu.after_yilu(dry=False)       # 没放成也要把背包备好
    assert prep


def test_release_off_still_prepares(monkeypatch, prep):
    st = Storage(monkeypatch, [YL])
    assert yilu.a_yilu_release(release=False, dry=False)
    assert st.clicks == []
    assert prep == [{"bag": 1, "heal": ["斯特尔", "吉米丽娅", "该隐", "闪光波克尔", "鱼龙王"],
                     "lead": "闪光波克尔", "close": True}]
    assert dailies.BAG["ready"] == "岚岚"


def test_env_off_never_releases(monkeypatch, prep):
    st = Storage(monkeypatch, [YL])
    monkeypatch.setenv("NIEO_NO_RELEASE", "1")
    assert yilu.a_yilu_release(dry=False)
    assert not pressed(st) and prep


def test_no_lanlan_today_prepares_tower(monkeypatch, prep):
    Storage(monkeypatch, [YL])
    monkeypatch.setattr(lanlan, "lanlan_prep_key", lambda now=None: None)
    assert yilu.after_yilu(False)
    assert prep[0]["lead"] == "斯特尔" and dailies.BAG["ready"] == "勇者之塔"


def test_saturday_uses_both_bags(monkeypatch, prep):
    Storage(monkeypatch, [YL])
    monkeypatch.setattr(lanlan, "lanlan_prep_key", lambda now=None: "岚岚六")
    assert yilu.after_yilu(False)
    assert [c["bag"] for c in prep] == [1, 2]
    assert "lead" not in prep[0]


def test_storage_stuck_open_fails(monkeypatch, prep):
    Storage(monkeypatch, [YL])
    monkeypatch.setitem(vars(shared), "close_storage", lambda: False)
    assert not yilu.after_yilu()
    assert prep == [] and dailies.BAG["ready"] is None


@pytest.mark.parametrize("stats, capped", [({"caught": 1}, False), ({"caught": 0}, True), ({}, False)])
def test_catch_never_blocks_dailies(monkeypatch, prep, stats, capped):
    Storage(monkeypatch, [YL])
    seen = {}

    def run_home(lp, n, home, **kw):
        lp.daily_max = capped
        seen.update(kw, home=home)
        return stats
    monkeypatch.setitem(vars(shared), "NewNieoLoop", lambda **k: SimpleNamespace())
    monkeypatch.setitem(vars(shared), "run_home", run_home)
    monkeypatch.setattr(dailies, "prep_for", lambda key: key == "依卢")
    assert yilu.a_yilu_step()
    assert seen["home"] == 108 and seen["rare"] and seen["catch_n"] == 1 and not seen["final_recover"]
    assert prep == []       # 只抓，不做准备

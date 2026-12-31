"""岚岚：日期窗口、打法钩子、重试和停止。对战循环是假的，只测传给它的钩子。"""
import datetime as dt
from types import SimpleNamespace

import numpy as np
import pytest

from pilot.base.clock import BEIJING
from pilot.modes import dailies, lanlan, shared


def bj(day, hour=12):
    return dt.datetime(2026, 12, day, hour, tzinfo=BEIJING)       # 2026-12-21 是周一


@pytest.mark.parametrize("now, nier, target, today", [
    (bj(21), 21, 21, True), (bj(22, 5), 21, 21, False), (bj(22), 22, 22, True),
    (bj(23), 23, 24, False), (bj(24, 2), 23, 24, True), (bj(24), 24, 24, True), (bj(25, 1), 24, 24, False),
    (bj(25), 25, 26, False), (bj(26, 3), 25, 26, True), (bj(26), 26, 26, True), (bj(27, 5), 26, 27, True),
    (bj(27), 27, 28, False), (bj(28, 4), 27, 28, True),
])
def test_day(now, nier, target, today):
    assert lanlan.lanlan_day(now) == (dt.date(2026, 12, nier), dt.date(2026, 12, target), today)


def test_plan_and_prep_key(tmp_path, monkeypatch):
    monkeypatch.setattr(lanlan, "DAY_DONE_DIR", str(tmp_path))
    assert lanlan.lanlan_prep_key(bj(21)) == "岚岚一"
    assert lanlan.lanlan_prep_key(bj(26)) == "岚岚六"
    assert lanlan.lanlan_prep_key(bj(27, 3)) == "岚岚"
    assert lanlan.lanlan_prep_key(bj(25)) is None
    lanlan.mark_won(dt.date(2026, 12, 21))
    assert lanlan.lanlan_prep_key(bj(21)) is None


def test_deferred_window():
    assert lanlan.deferred_lanlan_due(bj(27, 5), {})
    assert not lanlan.deferred_lanlan_due(bj(27, 5), {"lanlan": "x"})
    assert not lanlan.deferred_lanlan_due(bj(27, 6), {})
    assert not lanlan.deferred_lanlan_due(bj(26, 23), {})


def test_alt_does_not_mark_main(tmp_path, monkeypatch):
    monkeypatch.setattr(lanlan, "DAY_DONE_DIR", str(tmp_path))
    day = dt.date(2026, 12, 21)
    monkeypatch.setenv("NIEO_INSTANCE", "alt")
    lanlan.mark_won(day)
    assert lanlan.won(day)
    monkeypatch.setenv("NIEO_INSTANCE", "main")
    assert not lanlan.won(day)


def frame(hp=1.0):
    a = np.zeros((700, 1200, 3), int)
    a[28:35, 105:360] = (74, 33, 33)
    a[28:35, 105:105 + round(255 * hp)] = (255, 57, 0)
    return a


def test_probes():
    assert lanlan.own_hp(frame(0.5)) == pytest.approx(0.5, abs=0.01)
    assert lanlan.hp_healthy(frame(0.47)) and not lanlan.hp_healthy(frame(0.42))
    a = frame()
    assert lanlan.result_probe(a) is None
    a[285, 612] = (250, 250, 250)
    assert lanlan.result_probe(a) == "lose"
    a[285, 612] = a[279, 628] = (255, 255, 0)
    assert lanlan.result_probe(a) == "win"


class FakeWild:
    """假的对战底座。script = 每一步的 (场上颜色, 血量, 是否阵亡)；都走完 = 战斗结束。"""
    script = ()
    skill_result = True

    def __init__(self, grab, click, ck, poll_map, emit=print, dry_capture=False):
        self.acts, self.now = [], None

    def grab(self):
        return SimpleNamespace(color=self.now[0], hp=self.now[1]) if self.now else SimpleNamespace(color=None, hp=1)

    def emit(self, *a):
        pass

    def skill(self, n):
        self.acts.append(n)
        return self.skill_result

    def pp_potion(self):
        self.acts.append("pp")
        return True

    def escape(self):
        self.acts.append("逃")
        return True

    def switch_to(self, color, dead):
        self.acts.append(("死切" if dead else "切", color))
        return True

    def big_potion_mark(self):
        self.acts.append("血药")
        return True

    def battle_loop(self, ec, on_dead, on_round, on_enemy=None, max_s=900, stuck_s=30):
        rnd = 0
        for self.now in self.script:
            if self.now[2]:
                on_dead(self.grab())
            else:
                rnd += 1
                on_round(rnd)
        return 108


@pytest.fixture
def fighter(monkeypatch):
    wf = SimpleNamespace(WildFight=FakeWild, own_color=lambda a: a.color, enemy_color=lambda a: "灰",
                         item_panel_open=lambda a: True, in_battle_panel=lambda a: True)
    monkeypatch.setitem(vars(shared), "WF", wf)
    monkeypatch.setattr(lanlan, "own_hp", lambda a: a.hp)
    monkeypatch.setattr(lanlan, "hp_healthy", lambda a: a.hp >= 4 / 9)

    def make(script, res="win", skill=True):
        class F(lanlan.fighter_class()):
            big_potion = FakeWild.big_potion_mark

            def settle(self, wait=6):
                return res
        f = F(None, None, None, None)
        f.script, f.skill_result = script, skill
        return f
    return make


YE, PK, BL, GR = "黄", "粉", "亮蓝", "橄榄"


def test_thursday_full_run(fighter):
    f = fighter([(YE, 1, False)] * 2 + [(YE, 0, True), (PK, 1, False), (PK, 1, False), (PK, 0, True)]
                + [(BL, 1, False)] * 6)
    assert f.fight("thu") == "win"
    assert f.acts == [2, 2, ("死切", PK), 2, 1, ("死切", BL), 2, 2, 2, 3, 1, 1]


def test_second_dies_before_boom_adds_skill3(fighter):
    script = [(YE, 0, True), (PK, 0, True)] + [(BL, 1, False)] * 2
    f = fighter(script)
    f.fight("thu")
    assert f.acts[-2:] == [3, 2]
    f = fighter(script)
    f.fight("mon")
    assert f.acts[-2:] == [2, 2]


def test_lead_alive_after_quota_switches(fighter):
    f = fighter([(YE, 1, False)] * 5)
    f.fight("fri")
    assert f.acts == [2, 2, 2, 2, ("切", PK)]


def test_pp_result_does_not_advance(fighter):
    f = fighter([(YE, 1, False)] * 4, skill="pp")
    f.fight("tue")
    assert f.acts == [2, 2, 2, 2]


def test_last_dead_switches_then_flees(fighter):
    f = fighter([(YE, 0, True), (PK, 0, True), (BL, 0, True), (GR, 1, False)])
    assert f.fight("tue") == "escape"
    assert f.acts[-2:] == [("死切", GR), "逃"]


def test_fish_potion_limits(fighter):
    low = [(BL, 0.3, False)] * 6
    f = fighter(low)
    f.fight("tue")
    assert f.acts == ["血药"] * 4 + [2, 2]
    f = fighter(low)
    f.potion = False
    f.fight("tue")
    assert "血药" not in f.acts


def test_saturday_heals_once_before_attack(fighter):
    f = fighter([(PK, 1, False), (PK, 0, True)] + [(GR, 0.4, False)] * 5)
    f.fight_seq("sat")
    assert f.acts == [1, ("死切", GR), 1, 1, "血药", 3, 3]
    f = fighter([(PK, 1, False), (PK, 0, True)] + [(GR, 0.45, False)] * 3)
    f.fight_seq("sat")
    assert "血药" not in f.acts


def test_seq_finished_flees_and_potion_off_skips_pp(fighter):
    f = fighter([(PK, 1, False), (PK, 0, True)] + [(GR, 1, False)] * 8)
    assert f.fight_seq("sat") == "escape" and f.acts[-1] == "逃"
    f = fighter([("亮紫", 1, False)] * 15)
    f.potion = False
    f.fight_seq("weekly")
    assert "pp" not in f.acts and f.acts[:6] == [1, 3, 3, 1, 3, 4]


@pytest.fixture
def daily(tmp_path, monkeypatch):
    """a_lanlan 的外壳：记录动作，results 是每场结果。"""
    log = SimpleNamespace(preps=[], fights=0, clock=[bj(21)], results=[], clicks=[])
    monkeypatch.setattr(lanlan, "DAY_DONE_DIR", str(tmp_path))
    monkeypatch.setattr(lanlan, "beijing_now", lambda: log.clock[0])
    monkeypatch.setattr(lanlan, "nier_day", lambda now=None: (((now or log.clock[0]) - dt.timedelta(hours=6)).date()))
    monkeypatch.setattr(lanlan.time, "sleep", lambda s: None)
    monkeypatch.setattr(lanlan, "check_stop", lambda where="": None)
    monkeypatch.setattr(dailies, "prep_for", lambda k: log.preps.append(k) or True)
    for name, f in {"say": lambda *a: None, "save": lambda *a: None, "grab": lambda: None, "last_map": lambda: 108,
                    "click": lambda *a: log.clicks.append(a), "wait_box_change": lambda *a, **k: 1,
                    "wait": lambda *a: 1, "map_ready": lambda: True, "mode_start": lambda: True,
                    "in_battle_panel": None}.items():
        monkeypatch.setitem(vars(shared), name, f)

    def fight(plan):
        log.fights += 1
        return log.results.pop(0)
    monkeypatch.setattr(lanlan, "new_fight", lambda: SimpleNamespace(fight=fight, fight_seq=fight))
    return log


def test_retry_until_win_and_record(daily):
    daily.results = ["lose", "escape", "win"]
    assert lanlan.a_lanlan()
    assert daily.preps == ["岚岚一"] * 3 + ["岚岚胜后"]
    assert lanlan.won(dt.date(2026, 12, 21))
    assert lanlan.a_lanlan() and daily.fights == 3      # 赢过不再打


def test_not_today_skips(daily):
    daily.clock[0] = bj(25)
    assert lanlan.a_lanlan()
    assert daily.preps == [] and daily.clicks == []


def test_tries_are_bounded(daily):
    daily.results = ["lose"] * 9
    assert not lanlan.a_lanlan(max_tries=3)
    assert daily.fights == 3 and daily.preps[-1] == "岚岚胜后"
    assert not lanlan.a_lanlan(max_s=-1) and daily.fights == 3


def test_cannot_enter_gives_up(daily, monkeypatch):
    monkeypatch.setitem(vars(shared), "wait_box_change", lambda *a, **k: None)
    assert not lanlan.a_lanlan()
    assert daily.clicks == [tuple(lanlan.XY["岚岚"])] * lanlan.MAX_NO_ENTRY and daily.fights == 0


def test_window_closing_stops_before_battle(daily, monkeypatch):
    """点出对话框以后过了 06:00：不再点进战斗。"""
    daily.clock[0] = bj(27, 5)

    def dialog(*a, **k):
        daily.clock[0] = bj(27, 6)
        return 1
    monkeypatch.setitem(vars(shared), "wait_box_change", dialog)
    assert not lanlan.run_deferred_lanlan()
    assert daily.clicks == [tuple(lanlan.XY["岚岚"])]


def test_deferred_win_counts_even_if_cleanup_fails(daily, monkeypatch):
    daily.clock[0] = bj(27, 3)
    daily.results = ["win"]
    monkeypatch.setattr(dailies, "prep_for", lambda k: k != "岚岚胜后")
    assert lanlan.run_deferred_lanlan()


def test_deferred_outside_window_does_nothing(daily):
    daily.clock[0] = bj(27, 7)
    assert lanlan.run_deferred_lanlan() and daily.clicks == []

"""对战：假战斗从进场打到回地图。"""
import datetime as dt

import numpy as np
import pytest

from pilot.battle import rules
from pilot.battle import wild_fight as WF
from pilot.see import battle_view as V
from tests.pilot.fake_battle import FakeBattle

S, J, G, A = (rules.OURS[n] for n in ("斯特尔", "吉米丽娅", "该隐", "艾菲德斯"))


@pytest.fixture
def start(game, monkeypatch, tmp_path):
    monkeypatch.setattr(WF, "under_12h", lambda: True)
    monkeypatch.setattr(WF, "rare_species_now", lambda: None)
    monkeypatch.setattr(WF.WildFight, "fail_streak", 0)
    monkeypatch.setattr(WF.WildFight, "looked", True)
    for name in ("GACHA_FLAG", "GACHA_RECORD", "CAP_SEEN"):
        monkeypatch.setattr(rules, name, str(tmp_path / name))
    monkeypatch.setattr(rules.accounts, "LOGS_DIR", str(tmp_path))

    def make(enemy="紫", **kw):
        fight = {k: kw.pop(k) for k in ("mode", "pp", "home", "dry") if k in kw}
        b = FakeBattle(game, monkeypatch, enemy, **kw)
        return b, WF.WildFight(emit=lambda *a: None, **fight)

    return make


@pytest.mark.parametrize("color,half,mode,plan", [
    (None, True, None, "escape"), ("青", False, None, "nieo"), ("亮紫", False, None, "dar"),
    ("洋红", False, None, "flee_rare"), ("橙", False, None, "stay_rare"),
    ("紫", True, None, "skill4"), ("绿", True, None, "skill4"), ("墨绿", True, None, "skill3"),
    ("紫", False, None, "escape"), ("墨绿", False, "rare", "skill3"), ("墨绿", False, None, "escape")])
def test_plan(color, half, mode, plan):
    assert rules.plan_for(color, half, mode) == plan


def test_capsule_order():
    assert rules.capsule_order_for(None, "青", "nieo", 10)[:2] == ["黄", "橙"]
    assert rules.capsule_order_for(102, "橙", "stay_rare", 16)[0] == "黄"
    assert rules.capsule_order_for(None, "蓝绿", "stay_rare", 320)[0] == "黄"
    assert rules.capsule_order_for(None, "橙", "stay_rare", 320) == ["橙", "黄", "绿", "紫", "蓝"]


@pytest.mark.parametrize("enemy,skill", [("紫", 4), ("墨绿", 3)])
def test_normal(start, enemy, skill):
    pp = {3: 0, 4: 0}
    b, f = start(enemy, kill_on=3, pp=pp)
    assert f.run() == 320
    assert b.did == [(S, skill)] * 3 and pp[skill] == 3
    assert f.outcome == "击败" and not f.caught and f.recover == []


def test_stay_rare(start):
    """自爆、自爆，然后一控两扔。"""
    b, f = start("橙", catch_on=3)
    assert f.run() == 320
    assert b.did == [(S, 1), ("换", J), (J, 1), ("换", G), (G, 1), "橙", "橙", (G, 1), "橙"]
    assert f.caught and f.recover == [S, J, G]


def test_flee_rare(start):
    b, f = start("粉", catch_on=2)
    assert f.run() == 320
    assert b.did[4:] == [(G, 1), "橙", (G, 1), "橙"]


def test_nieo(start):
    b, f = start("青", catch_on=2)
    assert f.run() == 320
    assert b.did == [(S, 1), ("换", A), "黄", "黄"] and f.caught and f.recover == [S, A]


def test_dar_uses_second_row(start):
    b, f = start("亮紫", catch_on=2)
    b.capsules.append("无敌")
    b.capsules.append("超能")
    assert f.run() == 320
    assert b.did == ["超能", "超能"] and f.recover == []


def test_used_up_capsule_moves_on(start):
    """橙用完换黄，黄也没了换绿。"""
    b, f = start("粉", catch_on=1)
    b.capsules = ["蓝", "紫", "绿"]
    assert f.run() == 320
    assert b.did[-1] == "绿"


def test_escape_after_12h(start, monkeypatch):
    monkeypatch.setattr(WF, "under_12h", lambda: False)
    b, f = start("紫")
    assert f.run() == 320 and b.did == ["逃跑"] and f.outcome == "逃了"


def test_escape_when_pp_used_up(start):
    b, f = start("紫", pp={3: 0, 4: 30})
    assert f.run() == 320 and b.did == ["逃跑"]


@pytest.mark.parametrize("blue", [False, True])
def test_potion_when_no_pp(start, blue):
    """那格灰了，或者蓝着但点了没反应，就喝药，下回合再出；喝药那次不算用了技能。"""
    pp = {3: 0, 4: 0}
    b, f = start("紫", pp=pp)
    b.no_pp, b.no_pp_blue = {4}, blue
    assert f.run() == 320 and b.did == ["活力药剂", (S, 4)] and pp[4] == 1


def test_potion_every_20_controls(start):
    b, f = start("粉", catch_on=25)
    f.run()
    at = b.did.index("活力药剂")
    assert b.did[:at].count((G, 1)) == rules.CTRL_PP and b.did[at + 1] == (G, 1)
    assert "超时" not in b.did


@pytest.mark.parametrize("n", [1, 2, 4])
def test_swallowed_clicks(start, n):
    """点击被吞掉，同一回合里补上，不等到超时。"""
    b, f = start("橙", catch_on=1)
    b.on_turn = lambda: setattr(b, "eat_clicks", n)
    b.eat_clicks = n
    assert f.run() == 320
    assert "超时" not in b.did and b.did[-1] == "橙" and b.did[:3] == [(S, 1), ("换", J), (J, 1)]


def test_lead_is_not_stel(start):
    """首发就是吉米丽娅：倒下后直接换该隐，不再找吉米丽娅。"""
    b, f = start("橙")
    b.team[0], b.team[1] = b.team[1], b.team[0]
    assert f.run() == 320
    assert ("换", G) in b.did and ("换", J) not in b.did


def test_same_color_dead_one_is_skipped(start):
    """两只同色，前一只已经倒下，换后一只。"""
    b, f = start("橙")
    b.team[5], b.alive[1] = J, False
    assert f.run() == 320 and b.did[1] == ("换", J) and b.own == 2


def test_enemy_changes(start):
    """普通精灵变成尼奥，改用尼奥的打法。"""
    b, f = start("紫", kill_on=9, catch_on=1)
    turns = []

    def change():
        turns.append(1)
        b.enemy = "青"

    b.on_turn = change
    assert f.run() == 320 and b.did[0] == (S, 4) and b.did[-1] == "黄" and f.recover == [S, A]


def test_waiting_for_person_is_not_stuck(start):
    b, f = start("橙", catch_on=2)
    b.hold = b.t + 5
    assert f.run() == 320 and f.caught and not f.stuck


def test_stuck(start):
    b, f = start("紫", kill_on=2)
    b.new_turn = lambda: None
    assert f.run() is None and f.stuck


def test_no_map_number(start):
    b, f = start("紫")
    b.finish = lambda: setattr(b, "over", True)
    assert f.run() == -1 and f.outcome == "击败"


def test_dry_escapes_instead_of_capsule(start):
    b, f = start("青", dry=True)
    assert f.run() == 320 and b.did == [(S, 1), ("换", A), "逃跑"] and not f.caught


def test_out_of_capsules(start):
    for k in range(3):
        b, f = start("亮紫")
        assert f.run() == 320 and b.did == ["逃跑"]
        assert f.out_of_capsules == (k == 2)


def test_hooks_can_stop(start):
    b, f = start("红")
    assert f.battle_loop("红", lambda a: False, lambda rnd: "够了") == "够了"


def test_gacha_flag(start):
    start()
    have = {n: (0, 0) for n in ("橙", "黄", "绿")}
    rules.check_gacha_trigger(have)
    import os
    assert not os.path.exists(rules.GACHA_FLAG)
    have.pop("黄")
    rules.check_gacha_trigger(have)
    assert os.path.exists(rules.GACHA_FLAG)


def test_gacha_not_repeated(start):
    """扭完还是没有黄，不再跑一趟。"""
    import os
    b, _ = start()
    rules.check_gacha_trigger({"橙": 1, "黄": 1})
    open(rules.GACHA_RECORD, "w").close()
    os.utime(rules.GACHA_RECORD, (b.t + 9, b.t + 9))
    rules.check_gacha_trigger({"橙": 1})
    assert not os.path.exists(rules.GACHA_FLAG)


def test_panels_not_confused(start):
    b, _ = start("紫")
    is_open = {"skill": V.skill_panel_open, "capsule": V.capsule_panel_open, "item": V.item_panel_open, "switch": V.switch_panel_open}
    for name in is_open:
        b.panel = name
        a = b.frame()
        assert [k for k, f in is_open.items() if f(a)] == [name]


def test_online_time(tmp_path, monkeypatch):
    import os

    from pilot.base import online_timer as T
    now = dt.datetime(2026, 12, 29, 20, tzinfo=dt.timezone(dt.timedelta(hours=8)))
    monkeypatch.setattr(T.accounts, "GAME_LOG_DIR", str(tmp_path))
    monkeypatch.setattr(T, "login_uid", lambda s: s.split("uid=")[1].strip() if "uid=" in s else None)

    def log(name, uid, a, b):
        p = tmp_path / f"log-{name}.log"
        p.write_text(f"2026-12-{a}:00.123456789Z INFO uid={uid}\n2026-12-{b}:00.1Z INFO x\n")
        os.utime(p, (now.timestamp(), now.timestamp()))

    log("1", "1", "28T20:00", "29T00:00")       # 北京 4 点到 8 点，只算 6 点以后
    log("2", "1", "29T01:00", "29T04:30")
    log("3", "2", "29T01:00", "29T09:00")       # 别的号
    assert T.online_seconds("1", now) == pytest.approx(5.5 * 3600, abs=1)


def test_command_line(start, monkeypatch):
    from pilot.run import wild
    b, _ = start("紫")
    said = []
    monkeypatch.setattr(WF.screen, "say", lambda *a: said.append(a[0]))
    wild.main(["look"])
    assert b.did == [] and any("敌方 紫" in s for s in said)
    wild.main(["fight"])
    assert b.did == [(S, 4)]


@pytest.mark.parametrize("enemy,did", [("紫", [(S, 4)]), (None, ["逃跑"])])
def test_invite_is_declined(start, enemy, did):
    """打着打着有玩家发来邀请：点取消，接着打。"""
    b, f = start(enemy or "紫")
    b.box = "invite"
    if enemy:
        assert f.run() == 320
    else:
        assert f.escape()
    assert b.did == did


def test_capsules_are_looked_at_once_after_start(start):
    said = []
    for _ in range(2):
        b, f = start("紫")
        WF.WildFight.looked = bool(said)
        f.emit = said.append
        f.run()
        assert b.did == [("橄榄", 4)]           # 看完这回合照样出手，没有超时
    assert [s for s in said if s.startswith("胶囊还有")] == ["胶囊还有：蓝、紫、绿、橙、黄"]


def test_dar_capsules_empty(start):
    b, f = start("亮紫")
    said = []
    f.emit = said.append
    f.run()
    assert any("要补买" in s for s in said) and "逃跑" in b.did


def test_low_two_button_box_is_confirmed():
    assert WF.ESCAPE_CLICK["two_low"] == (498, 476) and WF.ESCAPE_CLICK["two"] == (517, 437)


def test_capsule_panel_is_not_switch_panel():
    """第二排第一格有超能胶囊时，捕捉面板不能认成切换面板，不然阵亡后换不了人。"""
    a = np.zeros((700, 1200, 3), np.uint8)
    a[665:685, 405:425] = (216, 216, 220)
    assert V.switch_panel_open(a)               # 只有「出战」按钮
    for x, y in V.SLOTS[:5]:
        a[y - 12:y + 12, x - 12:x + 12] = (190, 190, 195)
    assert V.capsule_panel_open(a) and not V.switch_panel_open(a)


def test_turn_after_own_switch_not_lost(start):
    """主动换人：换上时对方已经出完手、又轮到我了，这一回合要照常出手，不能等到超时。"""
    b, f = start("紫")
    did = []

    def on_round(rnd):
        did.append(rnd)
        if rnd == 1:
            f._turn_over = True         # switch_to 里倒计时走掉过，返回时已经是新回合
            return True
        return f.skill(4)

    f.battle_loop("紫", lambda a: False, on_round, max_s=30)
    assert did[:2] == [1, 2] and not f.stuck

"""背包放着要练的精灵时怎么开局，背包二怎么还原。"""
import pytest

from pilot.modes import alt_trainer, bag_two, ev_train, exp_level, gene_nature, shared


@pytest.fixture
def log(monkeypatch):
    out = []
    for name, res in {"open_bag": True, "bag_to": True, "close_bag": True, "bag2_open": True, "bag2_empty_all": True,
                      "restore_bag2": True, "refresh_to_shield": True}.items():
        monkeypatch.setitem(vars(shared), name, lambda *a, _n=name, _r=res, **k: out.append(_n) or _r)
    monkeypatch.setitem(vars(shared), "say", lambda *a: None)
    monkeypatch.setitem(vars(shared), "reconnect", lambda **kw: out.append(("刷新", kw)) or True)
    monkeypatch.setitem(vars(shared), "follow", lambda pet, bag: out.append(("跟随", pet)) or True)
    return out


@pytest.mark.parametrize("inst, colors, want", [
    ("main", ["橄榄", "亮蓝", "绿"], ("跟随", "鱼龙王")), ("main", ["红", "绿", "棕"], "close_bag")])
def test_own_team_start(log, monkeypatch, inst, colors, want):
    monkeypatch.setenv("NIEO_INSTANCE", inst)
    monkeypatch.setitem(vars(shared), "slot_colors", lambda: colors)
    assert bag_two.own_team_start()
    assert log[0] == ("刷新", {"lead": None, "follow": None}) and log[-1] == want


def test_reset_bag2_never_empties_bag1(log, monkeypatch):
    assert bag_two.reset_bag2() and log == ["bag2_open", "bag2_empty_all", "restore_bag2"]
    log.clear()
    monkeypatch.setitem(vars(shared), "bag2_open", lambda: False)
    assert not bag_two.reset_bag2() and not log


def test_ev_train_finds_the_pet_again(monkeypatch):
    """登录后格子会打乱，要跟着精灵走，不跟着格子走。"""
    bags = [[832, 306, 475], [475, 832, 306]]
    monkeypatch.setattr(ev_train, "bag_ids", lambda: bags.pop(0))
    monkeypatch.setitem(vars(shared), "own_team_start", lambda: True)
    assert ev_train.start(2) == 3
    for bad in ([[599, 599]], [[None, 306]], [[306, 832], [832, 475]]):
        bags[:] = bad
        with pytest.raises(ev_train.Halt):
            ev_train.start(1)


def test_look_commands_do_not_log_in_again(monkeypatch):
    started = []
    monkeypatch.setitem(vars(shared), "own_team_start", lambda: started.append(1))
    monkeypatch.setitem(vars(shared), "refresh_to_shield", lambda: started.append(1))
    monkeypatch.setattr(gene_nature, "wash", lambda *a, **k: True)
    monkeypatch.setattr(alt_trainer, "bag_ids", lambda: [])
    monkeypatch.setattr(alt_trainer, "on_test_server", lambda: True)
    assert gene_nature.main(["wash", "306", "胆小", "开朗"]) == 0 and alt_trainer.main(["look"]) == 0 and not started
    assert gene_nature.main(["wash", "306", "胆小", "开朗", "--go"]) == 1 and alt_trainer.main(["bag"]) == 1
    assert len(started) == 2


def test_exp_run_checks_hours_before_logging_in(monkeypatch):
    monkeypatch.setitem(vars(shared), "say", lambda *a: None)
    monkeypatch.setitem(vars(shared), "own_team_start", lambda: pytest.fail("不该登录"))
    monkeypatch.setattr(exp_level, "in_hours", lambda spare=0: False)
    assert exp_level.main(["run"]) == 1


@pytest.mark.parametrize("colors, back, took", [
    (["橄榄", "红", "黄", "粉", "绿", "亮蓝"], [5], [475]), (["橄榄", "红", "黄", "粉", "亮蓝", None], [], [475]),
    (["橄榄", "红", "黄", "粉", "亮紫", "亮蓝"], [], None),
    (["橄榄", "粉", "粉", "红", "黄", "亮蓝"], [], None)])         # 两只同色，分不清，不动
def test_refill_bag1_only_swaps_what_is_wrong(log, monkeypatch, colors, back, took):
    did, taken = [], []
    monkeypatch.setitem(vars(shared), "slot_colors", lambda: colors)
    monkeypatch.setattr(bag_two, "put_back", lambda slot: did.append(slot) or True)
    monkeypatch.setattr(bag_two, "take_team", lambda team: taken.append(list(team)) or True)
    assert bag_two.refill_bag1() is (took is not None)
    assert did == back and taken == ([took] if took else [])
    assert "bag2_empty_all" not in log

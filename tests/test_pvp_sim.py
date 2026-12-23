import numpy as np
import pytest

pytest.importorskip("numba")
from core.damage_calc import damage_rolls  # noqa: E402
from pvp_sim import engine as E, env, teams  # noqa: E402


def move(name):
    return E.MOVE_NAME.index(name)


def duel(a, b, ma=None, mb=None):
    """1 对 1 的单场环境；ma/mb 用技能名指定配招。"""
    t = np.full((1, 2, 6), -1)
    t[0, 0, 0], t[0, 1, 0] = teams.BY_NAME[a], teams.BY_NAME[b]
    x = env.Batch(1, lambda k: t, 0)
    for s, ms in ((0, ma), (1, mb)):
        for k, m in enumerate(ms or []):
            x.P[0, s, 0, E.MV0 + k] = move(m)
            x.P[0, s, 0, E.PP0 + k] = E.MOVES[move(m), E.M_PP]
    return x


def test_damage_matches_calculator():
    got = [E.raw_damage(150.0, 373, 200, 1.5, float(r)) for r in range(217, 256)]
    assert got == damage_rolls(100, 150, 373, 200, stab=1.5)
    crit = [E.raw_damage(150.0, 373, 200, 3.0, float(r)) for r in range(217, 256)]
    assert crit == damage_rolls(100, 150, 373, 200, stab=1.5, crit=True)


def test_every_effect_is_parsed():
    assert not (E.EFFS[:, :, 0] < 0).any()


def test_teams_respect_star_cap_and_class():
    t = teams.random_teams(np.random.default_rng(0), 200, cap=32)
    for x in t:
        assert teams.COST[x].sum() <= 32 and len(set(teams.CLS[x])) == 6


def test_mirror_is_fair():
    rng = np.random.default_rng(1)
    n = 8000

    def same(k):
        x = teams.random_teams(rng, k)
        return np.stack([x, x], 1)
    b = env.Batch(n, same, 1)
    r, fin = np.zeros(n), np.zeros(n, bool)
    for _ in range(120):
        d, rr = b.step(np.stack([b.greedy(0), b.greedy(1)], 1))
        r[d & ~fin] = rr[d & ~fin]
        fin |= d
        E.mask_batch(b.P, b.A, b.mask)
    assert fin.all()
    assert abs(r.mean()) < 0.04


def test_priority_beats_speed_and_boost():
    # 亨姆(298 速)的普通招 vs 哈尔浮(245 速)的快击(先制+2)：后者先手，把对方打到 0 时对方不能还手
    b = duel("亨姆", "哈尔浮", ["巨石坠落"], ["快击"])
    b.P[0, 0, 0, E.HP] = 1
    hp = b.P[0, 1, 0, E.HP]
    b.step(np.array([[0, 0]]))
    assert b.P[0, 0, 0, E.HP] == 0 and b.P[0, 1, 0, E.HP] == hp


def test_clear_boost_and_switch_clears_stage():
    b = duel("卡其沙", "尤纳斯", ["浓缩汁液"])
    b.A[0, 1, E.ST + 2] = 4
    b.A[0, 1, E.ST + 1] = -2
    b.P[0, 1, 0, E.PP0:E.PP3 + 1] = 0
    b.step(np.array([[0, 10]]))
    assert b.A[0, 1, E.ST + 2] == 0 and b.A[0, 1, E.ST + 1] == -2
    b.P[0, 1, 3] = teams.ROWS[0]
    b.A[0, 1, E.PSN] = 3
    b.step(np.array([[10, 7]]))
    assert b.A[0, 1, E.SLOT] == 3 and b.A[0, 1, E.PSN] == 0 and (b.A[0, 1, E.ST:E.ST + 6] == 0).all()


def test_second_control_in_a_row_fails():
    ctl = next(i for i in range(1, len(E.MOVES)) if E.MOVES[i, E.M_CTL] and E.MOVES[i, E.M_FAIL] == 2)
    hits = [0, 0]
    b = duel("尤纳斯", "亨姆")
    base = (b.P.copy(), b.A.copy(), b.S.copy())
    b.P[0, 1, 0, E.PP0:E.PP3 + 1] = 0
    base[0][:] = b.P
    for _ in range(300):
        b.P[:], b.A[:], b.S[:] = base
        b.P[0, 0, 0, E.MV0], b.P[0, 0, 0, E.PP0] = ctl, 20
        for n in range(2):
            b.A[0, 1, E.PAR:E.SEED + 1] = 0
            b.step(np.array([[0, 10]]))
            hits[n] += b.A[0, 1, E.PAR:E.SEED + 1].any()
    want = 0.4 + (E.MOVES[ctl, E.M_ACC] / 100 - 0.5) / 2
    assert abs(hits[0] / 300 - want) < 0.09 and hits[1] == 0


def test_turn_limit_judges_by_alive_then_hp():
    b = duel("尤纳斯", "亨姆")
    b.P[..., E.PP0:E.PP3 + 1] = 0
    b.P[0, 0, 0, E.HP] //= 2
    for i in range(50):
        d, r = b.step(np.array([[10, 10]]))
        assert d[0] == (i == 49)
    assert r[0] == -1


def test_forced_switch_costs_no_turn():
    b = env.Batch(1, lambda k: teams.random_teams(np.random.default_rng(3), 2).reshape(1, 2, 6), 0)
    b.P[0, 0, 0, E.HP] = 0
    E.mask_batch(b.P, b.A, b.mask)
    assert not b.mask[0, 0, :4].any() and b.mask[0, 1].tolist() == [False] * 10 + [True]
    b.step(np.array([[6, 10]]))
    assert b.G[0, 0] == 0 and b.A[0, 0, E.SLOT] == 2


def test_hidden_info():
    b = env.Batch(4, lambda k: teams.random_teams(np.random.default_rng(3), 2 * k).reshape(k, 2, 6), 0)
    p, _ = b.obs(0)
    assert p[:, 6, 0].all() and not p[:, 7:].any()          # 对方只看到首发
    assert not p[:, 6, 1 + env.PFEAT:].any()                # 没用过的技能看不到
    assert b.obs(0, full=True)[0][:, 6:, 0].all()

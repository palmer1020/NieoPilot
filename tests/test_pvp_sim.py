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


# ---- 正式服截图核对过的数值（pvp_sim/CALIBRATION.md）---------------------------
def rolls(up_atk=0, up_def=0, crit=1.0, burn=1.0, base=1.0):
    """同一招在不同强化/暴击/烧伤下的伤害区间，base = 0 级时的最高伤害。"""
    m = base * E.stage_mult(up_atk) / E.stage_mult(up_def) * (E.CRIT_MULT if crit > 1 else 1) * burn
    return m * 217 / 255, m


@pytest.mark.parametrize("group", [
    # (对方特防级数, 暴击, 烧伤减半, 实际伤害)；鱼龙王 滔天龙汲水 → 炽翼蝶
    [(0, 1, 1, 2092), (3, 1, 1, 894), (6, 1, .5, 276), (3, 1, .5, 391), (4, 2, .5, 664)],
    # 炽翼蝶 真红爆炎 → 鱼龙王，不含可能受降特防影响的那次暴击
    [(2, 1, 1, 87), (4, 1, 1, 64), (6, 1, 1, 46)],
])
def test_real_battle_damage_fits_one_base(group):
    ok = [b for b in np.arange(100, 3000, .5)
          if all(rolls(0, d, c, br, b)[0] - 1 <= x <= rolls(0, d, c, br, b)[1] + 1 for d, c, br, x in group)]
    assert ok


def test_burn_ticks_like_real_battle():
    # 实战：对方后手烧伤（剩 3），之后两回合各掉 1/8，第三回合不掉；鱼龙王 420 体力每次掉 52
    b = duel("鱼龙王", "亨姆")
    b.P[..., E.PP0:E.PP3 + 1] = 0
    b.P[0, 0, 0, E.HP] = b.P[0, 0, 0, E.MHP] = 420
    b.A[0, 0, E.BRN] = 3
    seen = []
    for _ in range(3):
        b.step(np.array([[10, 10]]))
        seen.append(int(b.P[0, 0, 0, E.HP]))
    assert seen == [368, 316, 316]


def test_fatigue_costs_three_actions_when_hit_first():
    b = duel("该隐", "亨姆", ["灵魂干涉"], ["巨石坠落"])
    b.P[0, 0, 0, E.SPE] = 999
    b.P[0, 0, 0, E.HP] = b.P[0, 0, 0, E.MHP] = 9999
    b.A[0, 0, E.MUST] = 1
    pp = b.P[0, 1, 0, E.PP0]
    used = []
    for a in (0, 10, 10, 10):
        b.step(np.array([[a, 0]]))
        used.append(int(pp - b.P[0, 1, 0, E.PP0]))
    assert used == [0, 0, 0, 1]


def test_fixed_damage_survives_switch_and_pauses_on_miss():
    b = env.Batch(1, lambda k: teams.random_teams(np.random.default_rng(3), 2).reshape(1, 2, 6), 0)
    b.P[..., E.PP0:E.PP3 + 1] = 0
    b.A[0, 0, E.FIXD], b.A[0, 0, E.FIXDX] = 5, 25
    b.step(np.array([[6, 10]]))
    assert b.P[0, 0, 2, E.HP] == b.P[0, 0, 2, E.MHP] - 25 and b.A[0, 0, E.FIXD] == 4
    m = move("巨石坠落")
    b.P[0, 1, 0, E.MV0], b.P[0, 1, 0, E.PP0] = m, 5
    b.A[0, 0, E.PHMISS] = b.A[0, 0, E.SPMISS] = 5       # 对方必定打空
    b.step(np.array([[10, 0]]))
    assert b.P[0, 0, 2, E.HP] == b.P[0, 0, 2, E.MHP] - 25 and b.A[0, 0, E.FIXD] == 4


def test_peak_self_ko_lead_like_real_battle():
    # 12-24 巅峰 5 场都一样：尤纳斯先手灵魂附体，亨姆那回合打不出来；补位的刹洛眼特攻、特防上升
    t = np.full((1, 2, 6), -1)
    t[0, 0, :2] = teams.BY_NAME["尤纳斯"], teams.BY_NAME["刹洛眼"]
    t[0, 1, 0] = teams.BY_NAME["亨姆"]
    b = env.Batch(1, lambda k: t, 0)
    b.P[0, 0, 0, E.MV0], b.P[0, 0, 0, E.PP0] = move("灵魂附体"), 1
    foe = b.P[0, 1, 0, E.HP]
    b.step(np.array([[0, 0]]))
    assert b.P[0, 0, 0, E.HP] == 0 and b.P[0, 1, 0, E.HP] == foe
    b.step(np.array([[5, 10]]))
    assert b.A[0, 0, E.SLOT] == 1
    st = b.A[0, 0, E.ST:E.ST + 6]
    assert st[2] > 0 and st[3] > 0 and st[[0, 1, 4, 5]].sum() == 0


def test_peak_damage_spread_fits_formula():
    # 5 场最后一击「疯狂射线」：对方剩 169/188/180/158/184，血条量出满血约 385，用计算器公式能同时解释
    left = [169, 188, 180, 158, 184]
    assert any(all(hp - x in damage_rolls(100, 120, 319, d, atk_up=1) for x in left)
               for hp in range(383, 388) for d in range(203, 318))


def test_ladder_sets_are_loaded():
    p = teams.PETS[teams.BY_NAME["朵拉格"]]
    names = [E.MOVE_NAME[E.MIDX[m]] for m in p["moves"]]
    assert names == ["青龙的震怒", "水之龙息", "暗涌突袭", "真龙闪"] and p["stats"][5] == 241
    assert teams.LADDER.sum() >= 45


def test_expert_clears_boost_and_finishes_with_priority():
    # 对方强化满 2 级、自己不会被一下打死：卡其沙用浓缩汁液消强
    b = duel("卡其沙", "尤纳斯", ["栖息", "剧毒喷射", "油性皮肤", "浓缩汁液"], ["心灵震爆"] * 4)
    b.A[0, 1, E.ST + 2] = 2
    assert b.expert(0)[0] == 3
    # 比对方慢，但先制招能收掉残血
    b = duel("泰勒斯", "尤纳斯", ["破空裂击", "闪光一击"], ["黑暗之门"] * 4)
    b.P[0, 1, 0, E.HP] = 5
    assert b.P[0, 0, 0, E.SPE] < b.P[0, 1, 0, E.SPE] and b.expert(0)[0] == 1


def test_dot_and_fixed_damage_are_visible():
    b = duel("巴斯特", "鲁斯王", ["痛苦撕裂"], ["剑舞"])
    P, A = b.P[0], b.A[0]
    assert E.dot_frac(P[1, 0], A[1], move("痛苦撕裂")) == pytest.approx(300 / P[1, 0, E.MHP] * .95)
    a = duel("奇吉克尔", "鲁斯王", ["星空火雨"])
    assert E.expected_frac(a.P[0, 0, 0], a.A[0, 0], a.P[0, 1, 0], a.A[0, 1], move("星空火雨")) > 100 / a.P[0, 1, 0, E.MHP]


def test_old_policy_still_loads():
    from pvp_sim import net
    import jax
    b = duel("巴斯特", "鲁斯王")
    net.act(net.load("pvp_sim/runs/v1/policy.npz"), jax.random.PRNGKey(0), *b.obs(0), b.mask[:, 0])


def test_damage_matches_ladder_video():
    """排位日记 55 第 6:36 起：双方面板都已知，三次伤害应落在 217–255 的随机幅度里。"""
    pets = E.DATA["pets"]

    def span(a, move, b, power):
        p, q = pets[teams.BY_NAME[a]], pets[teams.BY_NAME[b]]
        m = next(m for m in E.DATA["moves"] if m["name"] == move and m["id"] in p["learn"])
        x, y = (1, 2) if m["cat"] == 1 else (3, 4)
        mod = E.DATA["eff"][m["type"]][q["type"]] * E.DATA["stab"][m["type"]][p["type"]]
        return [E.raw_damage(float(power), p["stats"][x], q["stats"][y], mod, r) for r in (217.0, 255.0)]

    lo, hi = span("秘境卡鲁耶克", "异界幻象", "魔焰猩猩", 155)
    assert lo <= 337 <= hi and pets[teams.BY_NAME["魔焰猩猩"]]["stats"][0] == 382
    lo, hi = span("魔焰猩猩", "不灭之火", "秘境卡鲁耶克", 150)
    assert lo <= 263 <= hi
    lo, hi = span("魔焰猩猩", "音速火拳", "秘境卡鲁耶克", 70)
    assert lo <= 96 <= hi

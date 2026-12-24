"""尼尔号巅峰之战的本地对战模拟（numba，整批并行）。

规则来源：游玩须知 7.x / 16.4.3（先制、速度、能力等级、控制命中、1/24 暴击、连用限制、50 回合判定）；
伤害公式与 core/damage_calc.py 一致；技能效果编号对照一个开源怀旧服的说明和游戏自带提示。
没做的冷门效果（各只有 1–3 个技能用到）：51 69 73 82 91 103 104 110 545 609 80010。
12-23 用正式服岚岚/双塔的连续截图核对过（PVE，细节见 pvp_sim/CALIBRATION.md）：暴击 2 倍、能力等级倍率、
烧伤每回合 1/8 且攻击减半、异常按「自己出手时」扣回合、疲惫、效果 60 的定额伤害。其余仍待核对。12-24 又用 5 场巅峰录图核对了先手自爆、随机幅度；配招取自天梯录像（data/ladder_sets.json）。
"""
from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

import numba as nb
import numpy as np

_RAW = (Path(__file__).parent / "data" / "pvp_data.json").read_bytes()
DATA = json.loads(_RAW)
# numba 把技能表编进机器码缓存，换了数据还用旧缓存会读越界，所以缓存目录跟着数据走
nb.config.CACHE_DIR = str(Path(tempfile.gettempdir()) / f"pvp_sim_{hashlib.md5(_RAW).hexdigest()[:10]}")

# ---- 校准时改这里（✓ = 实战核对过）------------------------------------------
CRIT_MULT = 2.0          # ✓
STATUS_MIN, STATUS_MAX = 2, 3   # 烧伤 ✓；麻痹/睡眠/中毒/冻伤/石化按同样处理，未核对
FEAR_TURNS = 1           # 害怕
DOT_DIV = 8              # 烧伤 ✓（向下取整）；中毒/冻伤/寄生未核对
PUNISH_PER_STAGE = 20    # 效果 35：对方每级强化加多少威力
MAX_TURNS = 50

# ---- 技能表 -----------------------------------------------------------------
MF = 12
M_CAT, M_TYPE, M_POW, M_PP, M_ACC, M_MUST, M_CRIT, M_PRI, M_FAIL, M_CTL, M_DBL, M_FOE = range(MF)
NE = 7
MOVE_ID = [0] + [m["id"] for m in DATA["moves"]]
MOVE_NAME = ["-"] + [m["name"] for m in DATA["moves"]]
MIDX = {m: i for i, m in enumerate(MOVE_ID)}
MOVES = np.zeros((len(MOVE_ID), MF), np.int32)
EFFS = np.zeros((len(MOVE_ID), NE, 4), np.int32)
FOE_EFFECTS = {5, 10, 11, 12, 14, 15, 16, 22, 13, 33, 39, 85, 63, 94, 28, 38, 60, 76, 74, 75, 7, 180, 54}
for i, m in enumerate(DATA["moves"], 1):
    foe = m["cat"] != 4 or any(e[0] in FOE_EFFECTS for e in m["eff"])
    MOVES[i] = [m["cat"], m["type"], m["pow"], m["pp"], m["acc"], m["must"], m["crit"], m["pri"],
                m["failfrom"], m["ctl"], m["dbl"], foe]
    for j, e in enumerate(m["eff"]):
        EFFS[i, j] = e
TYPE_EFF = np.array(DATA["eff"], np.float64)
STAB = np.array(DATA["stab"], np.float64)
RAW_TYPE = {n: i for i, n in enumerate(DATA["types"])}
GRASS = RAW_TYPE["草"]
ELEC, FIRE = RAW_TYPE["电"], RAW_TYPE["火"]

TRAITS = ["", "叶绿", "流水", "炎火", "飞空", "蓄电", "机能", "碎裂", "平衡", "冰霜", "魔幻", "战意", "光环",
          "黑夜", "奇异", "威严", "圣灵", "精准", "会心", "坚硬", "回避", "顽强", "瞬杀", "回神", "汲取",
          "强袭", "精神", "免爆", "虚无", "带电", "中毒", "高热", "冰冷", "阴森", "睡眠", "反抗", "反驳",
          "忽略", "草率", "慌张", "反击", "抵抗", "反攻", "坚韧", "借风", "静电", "颤栗", "火热", "极寒"]
TRAIT_IDX = {t: i for i, t in enumerate(TRAITS)}  # 1..16 正好对应 16 个单属性的编号

# ---- 状态布局 ---------------------------------------------------------------
PF = 18
HP, MHP, ATK, DEF, SPA, SPD, SPE, PTYPE, PTRAIT, PIDX, MV0, MV1, MV2, MV3, PP0, PP1, PP2, PP3 = range(PF)
AF = 58
SLOT = 0
ST = 1                      # 1..6 攻 防 特攻 特防 速 命中
PAR, PSN, BRN, FRZ, FEAR, FTG, SLP, STONE, SEED = range(7, 16)
CRIT1, CRITALL, PHALF, SHALF, NOSTAT, NODROP, EVADE, BLOCK, SHIELD, ENDURE = range(16, 26)
DMGUP, DMGUPX, DMGDN, DMGDNX, REFL, REFLX, REGEN, REGENX, FIXD, FIXDX = range(26, 36)
MUST, ELUP, FIREDN, DRAINT, DRAINX, PHMISS, STMISS, SPMISS, TYPT, TYPE_ = range(36, 46)
TBOOST, TBTYPE, TBX, HITST, HITSTP, HITSTK, DOOM, FULLHEAL, COMBO, COMBOMV, FIRSTT = range(46, 57)
SAMEDEF = 57
TIMERS = np.array([CRIT1, CRITALL, PHALF, SHALF, NOSTAT, NODROP, EVADE, ENDURE, DMGUP, DMGDN, REFL, MUST,
                   ELUP, FIREDN, DRAINT, PHMISS, STMISS, SPMISS, TYPT, TBOOST, HITST, FIRSTT, SAMEDEF], np.int64)
SF = 8  # 每方的持久信息
FAILCNT, FAILKIND, LASTDMG, SEEN_CRIT2, ACTED, ENTER_CUT, ENTER_BOOST, MISSED = range(SF)
NACT = 11   # 0-3 技能，4-9 换到第 i 只，10 等待（对方补位时）

nj = nb.njit(cache=True, fastmath=False)


@nj
def seed(s):
    np.random.seed(s)


@nj
def stage_mult(k):
    return (2 + k) / 2.0 if k >= 0 else 2.0 / (2 - k)


@nj
def acc_mult(k):
    if k >= 0:
        return 1.0 + 0.5 * k
    return 1.0 - 0.15 * min(-k, 3) - 0.10 * max(-k - 3, 0)


@nj
def clear_active(a, slot):
    fx, fxx = a[FIXD], a[FIXDX]     # 效果 60 的定额伤害换精灵后仍在（实战见过传给第三只）
    a[:] = 0
    a[SLOT] = slot
    a[FIXD], a[FIXDX] = fx, fxx


@nj
def add_stage(a, i, d):
    if d < 0 and a[NODROP] > 0:
        return
    a[ST + i] = max(-6, min(6, a[ST + i] + d))


@nj
def put_status(a, kind, turns):
    if a[NOSTAT] > 0:
        return
    if turns <= 0:
        turns = FEAR_TURNS if kind == FEAR else np.random.randint(STATUS_MIN, STATUS_MAX + 1)
    a[kind] = max(a[kind], turns)


@nj
def has_status(a):
    for k in range(PAR, STONE + 1):
        if a[k] > 0:
            return True
    return False


@nj
def heal(p, n):
    if p[HP] > 0:
        p[HP] = min(p[MHP], p[HP] + n)


@nj
def cur_type(p, a):
    return a[TYPE_] if a[TYPT] > 0 else p[PTYPE]


@nj
def raw_damage(power, atk, dfn, mods, r):
    """与 core/damage_calc.damage_rolls 同一公式（100 级）。"""
    return int(np.floor((42.0 * power * atk / dfn / 50.0 + 2.0) * mods * r / 255.0))


@nj
def attack_stats(p, a, q, b, cat):
    if cat == 1:
        x, y = p[ATK], q[DEF]
        ka, kd = a[ST], b[ST + 1]
        if b[SAMEDEF] > 0:
            y = p[DEF]
    else:
        x, y = p[SPA], q[SPD]
        ka, kd = a[ST + 2], b[ST + 3]
    return int(x * stage_mult(ka)), max(1, int(y * stage_mult(kd)))


@nj
def expected_frac(p, a, q, b, m):
    """这一招大概打掉对方当前这只多少比例体力（给观测和贪心对手用）。"""
    if m == 0 or MOVES[m, M_CAT] == 4 or q[MHP] <= 0:
        return 0.0
    x, y = attack_stats(p, a, q, b, MOVES[m, M_CAT])
    t = MOVES[m, M_TYPE]
    pw = float(MOVES[m, M_POW])
    hits = 1.0
    add = 0.0
    for j in range(NE):
        e = EFFS[m, j, 0]
        if e == 0:
            break
        if e == 31:
            hits = (EFFS[m, j, 1] + EFFS[m, j, 2]) / 2.0
        elif e == 29:
            add += EFFS[m, j, 1]
        elif e == 111:
            add += 100
        elif e == 93:
            add += EFFS[m, j, 1] * EFFS[m, j, 2] / 100.0
        elif e == 28:
            add += q[MHP] // max(1, EFFS[m, j, 1])
        elif e == 9 and a[COMBOMV] == m:
            pw = min(pw + EFFS[m, j, 1] * a[COMBO], float(max(EFFS[m, j, 2], MOVES[m, M_POW])))
        elif e == 61:
            pw = 100.0
        elif e == 70:
            pw = 185.0
        elif e == 1901:
            pw = 155.0
        elif e == 2 and q[HP] * 2 <= q[MHP]:
            pw *= 2
    if pw <= 0:
        return add / q[MHP]
    mod = TYPE_EFF[t, cur_type(q, b)] * STAB[t, cur_type(p, a)]
    if mod <= 0:
        return 0.0
    if a[BRN] > 0:
        pw *= 0.5
    if (MOVES[m, M_CAT] == 1 and b[PHALF] > 0) or (MOVES[m, M_CAT] == 2 and b[SHALF] > 0):
        mod *= 0.5
    if a[CRITALL] > 0:
        mod *= CRIT_MULT
    d = raw_damage(pw, x, y, mod, 236.0) * hits + add
    return d / q[MHP] * min(100, MOVES[m, M_ACC]) / 100.0


@nj
def dot_frac(q, b, m):
    """这一招挂上的持续扣血，按扣 3 回合估，占对方最大体力的比例。已经挂着的不重复算。"""
    v = 0.0
    if m == 0 or q[MHP] <= 0:
        return v
    for j in range(NE):
        e, x, y, z = EFFS[m, j, 0], EFFS[m, j, 1], EFFS[m, j, 2], EFFS[m, j, 3]
        if e == 0:
            break
        if e == 60 and b[FIXD] == 0:
            v += min(x, 3) * y / q[MHP]
        elif e == 76 and b[FIXD] == 0:
            v += x / 100.0 * min(y, 3) * z / q[MHP]
        elif e in (11, 12, 14) and not has_status(b):
            v += x / 100.0 * 2.0 / DOT_DIV
    return v * min(100, MOVES[m, M_ACC]) / 100.0


@nj
def deal(q, b, d):
    """对 q 造成 d 点伤害，处理挡伤/护盾/保底，返回实际掉血。"""
    if d <= 0:
        return 0
    if b[SHIELD] > 0:
        s = min(b[SHIELD], d)
        b[SHIELD] -= s
        d -= s
    if d >= q[HP]:
        if b[ENDURE] > 0:
            d = q[HP] - 1
        elif TR_ENDURE == q[PTRAIT] and np.random.random() < 0.03:
            d = q[HP] - 1
    d = min(d, q[HP])
    q[HP] -= d
    return d


TR_ENDURE = TRAIT_IDX["顽强"]
T = {k: TRAIT_IDX[k] for k in TRAITS}
T_ACC, T_CRIT, T_HARD, T_DODGE, T_KILL, T_BACK, T_SUCK = (T[k] for k in ("精准", "会心", "坚硬", "回避", "瞬杀", "回神", "汲取"))
T_PH, T_SP, T_NOCRIT, T_VOID = (T[k] for k in ("强袭", "精神", "免爆", "虚无"))
T_HITST, T_DOWN, T_UP, T_ATKST = T["带电"], T["反抗"], T["反击"], T["静电"]
HITST_KIND = np.array([PAR, PSN, BRN, FRZ, FEAR, SLP])
ATKST_KIND = np.array([PAR, FEAR, BRN, FRZ])


@nj
def use_move(P, A, S, s, k, first):
    """s 方出第 k 个技能。first: 本回合是否先手。"""
    o = 1 - s
    p, a = P[s, A[s, SLOT]], A[s]
    q, b = P[o, A[o, SLOT]], A[o]
    S[s, ACTED] = 1
    S[s, MISSED] = 0
    # 不能行动的状态：每次本该出手时扣 1 回合
    stuck = False
    for z in (FTG, PAR, FEAR, SLP, STONE):
        if a[z] > 0:
            a[z] -= 1
            stuck = True
    if stuck:
        S[s, FAILCNT] = 0
        a[COMBO] = 0
        return
    m = p[MV0 + k]
    if m == 0 or p[PP0 + k] <= 0:
        return
    p[PP0 + k] -= 1
    cat, mt = MOVES[m, M_CAT], MOVES[m, M_TYPE]
    # 连用限制：控制类第 2 次、回避挡伤类第 3 次起失败
    ff = MOVES[m, M_FAIL]
    kind = 0 if ff == 0 else (1 if MOVES[m, M_CTL] else 2)
    if kind and S[s, FAILKIND] == kind:
        S[s, FAILCNT] += 1
    else:
        S[s, FAILCNT] = 1 if kind else 0
    S[s, FAILKIND] = kind
    limited = kind > 0 and S[s, FAILCNT] >= ff
    if a[COMBOMV] != m:
        a[COMBO] = 0
        a[COMBOMV] = m
    foe = MOVES[m, M_FOE] == 1
    # ---- 命中
    if limited and kind == 2:
        S[s, MISSED] = 1
        return
    acc = MOVES[m, M_ACC] / 100.0
    am = acc_mult(a[ST + 5])
    if kind == 1:
        acc = 0.4 + (acc - 0.5) / 2.0
        hit = acc * (am - 1.0) if limited else acc * am
    else:
        hit = acc * am
    if p[PTRAIT] == T_ACC:
        hit += 0.05
    if MOVES[m, M_MUST] == 1 or a[MUST] > 0:
        hit = 2.0
    if foe:
        if q[PTRAIT] == T_DODGE and hit < 2.0:
            hit -= 0.05
        if b[EVADE] > 0 and S[o, ACTED] == 1:
            hit = 0.0
        if (cat == 1 and b[PHMISS] > 0) or (cat == 2 and b[SPMISS] > 0) or (cat == 4 and b[STMISS] > 0):
            hit = 0.0
    if q[HP] <= 0 and foe:
        return
    if np.random.random() >= hit:
        a[COMBO] = 0
        S[s, MISSED] = 1
        for j in range(NE):
            if EFFS[m, j, 0] == 72:
                p[HP] = 0
        return

    E = EFFS[m]
    done = 0
    if cat != 4:
        pw = float(MOVES[m, M_POW])
        mods = 1.0
        hits = 1
        fixed = 0
        leave1 = False
        kill = False
        direct = -1
        crit_add = 0.0
        floor_d = 0
        for j in range(NE):
            e, x, y, z = E[j, 0], E[j, 1], E[j, 2], E[j, 3]
            if e == 0:
                break
            if e == 2 and q[HP] * 2 < q[MHP]:
                pw *= 2
            elif e == 30 and not first:
                pw *= 2
            elif e == 40 and first:
                pw *= 2
            elif e == 37 and q[MHP] > 0 and p[HP] * x < p[MHP]:
                pw *= y
            elif e == 35:
                up = 0
                for i in range(6):
                    up += max(0, b[ST + i])
                pw += PUNISH_PER_STAGE * up
            elif e == 9:
                pw = min(pw + x * a[COMBO], float(max(y, MOVES[m, M_POW])))
            elif e == 31:
                hits = np.random.randint(x, y + 1)
            elif e == 29:
                fixed += x
            elif e == 93:
                if np.random.random() * 100 < x:
                    fixed += y
            elif e == 111:
                fixed += 100
            elif e == 8:
                leave1 = True
            elif e == 36:
                kill = kill or np.random.random() * 100 < x
            elif e == 88:
                if np.random.random() * 100 < x:
                    mods *= y
            elif e == 61:
                pw = float(np.random.randint(50, 151))
            elif e == 70:
                pw = float(np.random.randint(150, 221))
            elif e == 1901:
                pw = 155.0
            elif e == 64 and has_status(a):
                mods *= 2
            elif e == 96 and b[BRN] > 0:
                pw *= 2
            elif e == 102 and b[PAR] > 0:
                pw *= 2
            elif e == 95 and b[SLP] > 0:
                crit_add += x / 16.0
            elif e == 135:
                floor_d = x
            elif e == 7:
                direct = q[HP] - p[HP] if q[HP] > p[HP] else 0
            elif e == 34:
                direct = S[s, LASTDMG] * x
            elif e == 28:
                fixed += q[MHP] // max(1, x)
        if MOVES[m, M_DBL] == 1 and has_status(b):
            pw *= 2
        if a[BRN] > 0:
            pw *= 0.5
        eff = TYPE_EFF[mt, cur_type(q, b)]
        mods *= eff * STAB[mt, cur_type(p, a)]
        tr = p[PTRAIT]
        if tr == mt and tr <= 16:
            mods *= 1.05
        if (tr == T_PH and cat == 1) or (tr == T_SP and cat == 2):
            mods *= 1.03
        if tr == T_KILL and np.random.random() < 0.03:
            kill = True
        if a[DMGUP] > 0:
            mods *= a[DMGUPX]
        if a[DMGDN] > 0:
            mods /= max(1, a[DMGDNX])
        if a[ELUP] > 0 and mt == ELEC:
            mods *= 2
        if a[TBOOST] > 0 and mt == a[TBTYPE]:
            mods *= max(1, a[TBX])
        if b[FIREDN] > 0 and mt == FIRE:
            mods *= 0.5
        if (cat == 1 and b[PHALF] > 0) or (cat == 2 and b[SHALF] > 0):
            mods *= 0.5
        if q[PTRAIT] == T_HARD:
            mods *= 0.95
        cr = MOVES[m, M_CRIT] / 16.0 if MOVES[m, M_CRIT] >= 0 else 1 / 24.0
        cr += crit_add
        if a[CRIT1] > 0:
            cr += 1 / 16.0
        if tr == T_CRIT:
            cr += 1 / 16.0
        if q[PTRAIT] == T_NOCRIT:
            cr -= 1 / 24.0
        if a[CRITALL] > 0:
            cr = 1.0
        x, y = attack_stats(p, a, q, b, cat)
        total = 0
        if eff > 0:
            if direct >= 0:
                total = direct
            elif pw > 0:
                for _ in range(max(1, hits)):
                    c = CRIT_MULT if np.random.random() < cr else 1.0
                    total += raw_damage(pw, x, y, mods * c, float(np.random.randint(217, 256)))
            total = max(total, floor_d) + fixed
            if kill:
                total = q[HP]
        if q[PTRAIT] == T_VOID and np.random.random() < 0.03:
            total = 0
        if total > 0 and b[BLOCK] > 0:
            b[BLOCK] -= 1
            total = 0
        if leave1 and total >= q[HP]:
            total = q[HP] - 1
        done = deal(q, b, total)
        S[o, LASTDMG] = done
        if done > 0:
            b[SLP] = 0  # 被攻击打醒
        a[COMBO] += 1
        if eff <= 0:
            return
        # 受击反应
        if done > 0:
            if b[REFL] > 0:
                p[HP] = max(0, p[HP] - done // max(1, b[REFLX]))
            if cat == 1 and b[HITST] > 0 and np.random.random() * 100 < b[HITSTP]:
                put_status(a, b[HITSTK], 0)
            t2 = q[PTRAIT]
            if cat == 1 and T_HITST <= t2 < T_HITST + 6 and np.random.random() < 0.03:
                put_status(a, HITST_KIND[t2 - T_HITST], 0)
            if cat == 2 and T_DOWN <= t2 < T_DOWN + 5 and np.random.random() < 0.05:
                add_stage(a, t2 - T_DOWN, -1)
            if T_UP <= t2 < T_UP + 5 and np.random.random() < 0.05:
                add_stage(b, t2 - T_UP, 1)
            if T_ATKST <= tr < T_ATKST + 4 and cat == (1 if tr < T_ATKST + 2 else 2) and np.random.random() < 0.03:
                put_status(b, ATKST_KIND[tr - T_ATKST], 0)
            if t2 == T_BACK and 0 < q[HP] * 8 <= q[MHP] and np.random.random() < 0.03:
                q[HP] = q[MHP]
            if tr == T_SUCK:
                heal(p, int(done * 0.06))
            if a[DRAINT] > 0:
                heal(p, done // max(1, a[DRAINX]))

    # ---- 附加效果
    for j in range(NE):
        e, x, y, z = E[j, 0], E[j, 1], E[j, 2], E[j, 3]
        if e == 0:
            break
        rnd = np.random.random() * 100
        if e == 4:
            if rnd < y:
                add_stage(a, x, z)
        elif e == 5:
            if rnd < y:
                add_stage(b, x, z)
        elif e == 10:
            if rnd < x:
                put_status(b, PAR, 0)
        elif e == 11:
            if rnd < x:
                put_status(b, PSN, 0)
        elif e == 12:
            if rnd < x:
                put_status(b, BRN, 0)
        elif e == 14:
            if rnd < x:
                put_status(b, FRZ, 0)
        elif e == 15:
            if rnd < x:
                put_status(b, FEAR, 0)
        elif e == 16:
            if rnd < x:
                put_status(b, SLP, 0)
        elif e == 94:
            if rnd < x:
                put_status(b, STONE, 0)
        elif e == 22:
            if rnd < x:
                put_status(b, FTG, y + 1)      # 「疲惫 2 回合」当回合先扣一次，后手方共 3 次不能动
        elif e == 20:
            if rnd < x:
                a[FTG] = max(a[FTG], y)
        elif e == 74:
            if rnd < 30:
                put_status(b, int(np.random.randint(PSN, FRZ + 1)), 0)
        elif e == 75:
            if rnd < 30:
                w = np.random.randint(0, 3)
                put_status(b, PAR if w == 0 else SLP if w == 1 else FEAR, 0)
        elif e == 13:
            if cur_type(q, b) != GRASS and b[SEED] == 0:
                b[SEED] = x
        elif e == 1:
            heal(p, done // 2)
        elif e == 101:
            heal(p, done * x // 100)
        elif e == 105:
            heal(p, done // max(1, x))
        elif e == 687:
            if has_status(b):
                heal(p, done * x // 100)
        elif e == 6:
            p[HP] = max(0, p[HP] - done // max(1, x))
        elif e == 422:
            deal(q, b, done * x // 100)
        elif e == 33:
            for i in range(6):
                b[ST + i] = min(0, b[ST + i])
        elif e == 85:
            for i in range(6):
                if b[ST + i] > 0:
                    add_stage(a, i, b[ST + i])
                    b[ST + i] = 0
        elif e == 3:
            for i in range(6):
                a[ST + i] = max(0, a[ST + i])
        elif e == 63:
            for i in range(6):
                if a[ST + i] < 0:
                    add_stage(b, i, a[ST + i])
                    a[ST + i] = 0
        elif e == 43:
            heal(p, p[MHP] // max(1, x))
        elif e == 201:
            for i in range(6):
                heal(P[s, i], P[s, i, MHP] // max(1, y))
        elif e == 39:
            if rnd < x:
                for i in range(4):
                    q[PP0 + i] = max(0, q[PP0 + i] - y)
        elif e == 87:
            for i in range(4):
                if p[MV0 + i] > 0:
                    p[PP0 + i] = MOVES[p[MV0 + i], M_PP]
        elif e == 32:
            a[CRIT1] = x + 1
        elif e == 58:
            a[CRITALL] = x + 1
        elif e == 50:
            a[PHALF] = x
        elif e == 44:
            a[SHALF] = x
        elif e == 48:
            a[NOSTAT] = x
        elif e == 47:
            a[NODROP] = x
        elif e == 52:
            a[EVADE] = x
        elif e == 46:
            a[BLOCK] = x
        elif e == 49:
            a[SHIELD] = x
        elif e == 68:
            a[ENDURE] = x
        elif e == 53 or e == 90 or e == 98:
            a[DMGUP], a[DMGUPX] = x + 1, y
        elif e == 54:
            b[DMGDN], b[DMGDNX] = x, y
        elif e == 21:
            a[REFL], a[REFLX] = np.random.randint(x, max(x, y) + 1), z
        elif e == 57:
            a[REGEN], a[REGENX] = x, p[MHP] // max(1, y)
        elif e == 77:
            a[REGEN], a[REGENX] = x, y
        elif e == 60:
            b[FIXD], b[FIXDX] = x, y
        elif e == 76:
            if rnd < x:
                b[FIXD], b[FIXDX] = y, z
        elif e == 81:
            a[MUST] = x + 1
        elif e == 42:
            a[ELUP] = np.random.randint(x, max(x, y) + 1) + 1
        elif e == 41:
            a[FIREDN] = np.random.randint(x, max(x, y) + 1)
        elif e == 65:
            a[TBOOST], a[TBTYPE], a[TBX] = x + 1, y, z
        elif e == 89:
            a[DRAINT], a[DRAINX] = x + 1, y
        elif e == 78:
            a[PHMISS] = x
        elif e == 86:
            a[STMISS] = x
        elif e == 106:
            a[SPMISS] = x
        elif e == 56:
            a[TYPT], a[TYPE_] = x, cur_type(q, b)
        elif e == 55:
            t1, t2_ = cur_type(p, a), cur_type(q, b)
            a[TYPT], a[TYPE_], b[TYPT], b[TYPE_] = x, t2_, x, t1
        elif e == 45:
            a[SAMEDEF] = x
        elif e == 84:
            a[HITST], a[HITSTP], a[HITSTK] = x, y, PAR
        elif e == 92:
            a[HITST], a[HITSTP], a[HITSTK] = x, y, FRZ
        elif e == 108 or e == 80012:
            a[HITST], a[HITSTP], a[HITSTK] = x, y, BRN
        elif e == 62:
            b[DOOM] = x
        elif e == 66:
            if q[HP] <= 0:
                heal(p, p[MHP] // max(1, x))
        elif e == 67:
            if q[HP] <= 0:
                S[o, ENTER_CUT] = x
        elif e == 38:
            q[MHP] = max(1, q[MHP] - x)
            q[HP] = min(q[HP], q[MHP])
        elif e == 80:
            c = p[HP] // 2
            p[HP] -= c
            deal(q, b, c)
        elif e == 79:
            p[HP] -= p[HP] // 2
            add_stage(a, 2, 2)
            add_stage(a, 4, 1)
            add_stage(a, 5, 1)
        elif e == 59:                          # 参数是两项能力的编号，下一只登场时各 +1
            p[HP] = 0
            S[s, ENTER_BOOST] = 100 + 10 * x + y
        elif e == 71:
            p[HP] = 0
            S[s, ENTER_BOOST] = 2
        elif e == 7 and cat != 4:
            pass
        elif e == 83:
            a[FIRSTT] = 3
        elif e == 1635:
            heal(p, x)
            a[FULLHEAL] = y + 1
        elif e == 180:
            for t in TIMERS:
                b[t] = 0


@nj
def alive_count(P, s):
    n = 0
    for i in range(6):
        n += P[s, i, HP] > 0
    return n


@nj
def enter(P, A, S, SEEN, s, slot):
    clear_active(A[s], slot)
    SEEN[s, slot] = 1
    p = P[s, slot]
    if S[s, ENTER_CUT] > 0:
        p[HP] = max(1, p[HP] - p[MHP] // S[s, ENTER_CUT])
        S[s, ENTER_CUT] = 0
    if S[s, ENTER_BOOST] >= 100:
        add_stage(A[s], (S[s, ENTER_BOOST] - 100) // 10, 1)
        add_stage(A[s], (S[s, ENTER_BOOST] - 100) % 10, 1)
    elif S[s, ENTER_BOOST] == 2:
        A[s, CRITALL] = 2
    S[s, ENTER_BOOST] = 0
    S[s, FAILCNT] = 0
    S[s, FAILKIND] = 0


@nj
def dot_slot(A, s, dot):
    """轮到自己出手后，中毒/烧伤/冻伤各扣 1 回合；还有剩的回合末才掉血（所以刚好扣到 0 的那回合不掉血）。"""
    a = A[s]
    for z in (PSN, BRN, FRZ):
        if a[z] > 0:
            a[z] -= 1
            if a[z] > 0:
                dot[s] += 1


@nj
def end_turn(P, A, S, dot):
    for s in range(2):
        a, p = A[s], P[s, A[s, SLOT]]
        b, q = A[1 - s], P[1 - s, A[1 - s, SLOT]]
        if p[HP] <= 0:
            continue
        for _ in range(dot[s]):
            p[HP] = max(0, p[HP] - p[MHP] // DOT_DIV)
        if a[SEED] > 0:
            a[SEED] -= 1
            d = min(p[HP], p[MHP] // DOT_DIV)
            p[HP] -= d
            heal(q, d)
        if a[FIXD] > 0 and S[1 - s, MISSED] == 0:     # 施加方这回合打空就不掉血、也不扣次数
            a[FIXD] -= 1
            p[HP] = max(0, p[HP] - a[FIXDX])
        if a[REGEN] > 0:
            a[REGEN] -= 1
            heal(p, a[REGENX])
        if a[DOOM] > 0:
            a[DOOM] -= 1
            if a[DOOM] == 0:
                p[HP] = 0
        if a[FULLHEAL] > 0:
            a[FULLHEAL] -= 1
            if a[FULLHEAL] == 0 and p[HP] > 0:
                p[HP] = p[MHP]
        for t in TIMERS:
            if a[t] > 0:
                a[t] -= 1


@nj
def hp_sum(P, s):
    v = 0.0
    for i in range(6):
        if P[s, i, MHP] > 0:
            v += P[s, i, HP] / P[s, i, MHP]
    return v


@nj
def mask_one(P, A, s, out):
    """合法动作。任一方当前这只倒下 = 补位阶段：倒下的一方选人，另一方只能等待。"""
    out[:] = False
    o = 1 - s
    me = P[s, A[s, SLOT], HP] <= 0
    opp = P[o, A[o, SLOT], HP] <= 0
    if opp and not me:
        out[10] = True
        return
    for i in range(6):
        if P[s, i, HP] > 0 and i != A[s, SLOT]:
            out[4 + i] = True
    if not me:
        p = P[s, A[s, SLOT]]
        any_pp = False
        for k in range(4):
            if p[MV0 + k] > 0 and p[PP0 + k] > 0:
                out[k] = True
                any_pp = True
        if not any_pp:
            out[10] = True


@nj
def step_one(P, A, S, G, SEEN, MSEEN, a0, a1):
    """走一步。返回 (是否结束, 0 号方结果 1/0/-1)。G[0]=回合数。"""
    acts = (a0, a1)
    down0 = P[0, A[0, SLOT], HP] <= 0
    down1 = P[1, A[1, SLOT], HP] <= 0
    if down0 or down1:
        for s in range(2):
            if (down0 if s == 0 else down1) and 4 <= acts[s] < 10:
                enter(P, A, S, SEEN, s, acts[s] - 4)
        return False, 0
    S[:, LASTDMG] = 0
    S[:, ACTED] = 0
    S[:, MISSED] = 0
    # 换精灵先于技能
    for s in range(2):
        if 4 <= acts[s] < 10:
            enter(P, A, S, SEEN, s, acts[s] - 4)
    pr = np.zeros(2)
    for s in range(2):
        if acts[s] < 4:
            p = P[s, A[s, SLOT]]
            m = p[MV0 + acts[s]]
            MSEEN[s, A[s, SLOT], acts[s]] = 1
            spd = int(p[SPE] * stage_mult(A[s, ST + 4]))
            pri = MOVES[m, M_PRI] + (50 if A[s, FIRSTT] > 0 else 0)
            pr[s] = pri * 1e5 + spd
        else:
            pr[s] = -1e9
    if pr[0] == pr[1]:
        f = np.random.randint(0, 2)
    else:
        f = 0 if pr[0] > pr[1] else 1
    dot = np.zeros(2, np.int64)
    for n in range(2):
        s = f if n == 0 else 1 - f
        if acts[s] < 4 and P[s, A[s, SLOT], HP] > 0:
            use_move(P, A, S, s, acts[s], n == 0)
        else:
            S[s, FAILCNT] = 0
        if acts[s] < 4 or acts[s] == 10:      # 换精灵的一方本回合先换完，之后才中的异常留到下回合再扣
            dot_slot(A, s, dot)
    end_turn(P, A, S, dot)
    G[0] += 1
    n0, n1 = alive_count(P, 0), alive_count(P, 1)
    if n0 == 0 or n1 == 0:
        return True, (1 if n0 > 0 else -1 if n1 > 0 else 0)
    if G[0] >= MAX_TURNS:
        if n0 != n1:
            return True, (1 if n0 > n1 else -1)
        h0, h1 = hp_sum(P, 0), hp_sum(P, 1)
        return True, (1 if h0 > h1 + 1e-9 else -1 if h1 > h0 + 1e-9 else 0)
    return False, 0


@nb.njit(cache=True, parallel=True)
def step_batch(P, A, S, G, SEEN, MSEEN, acts, done, res):
    for i in nb.prange(P.shape[0]):
        d, r = step_one(P[i], A[i], S[i], G[i], SEEN[i], MSEEN[i], acts[i, 0], acts[i, 1])
        done[i] = d
        res[i] = r


@nb.njit(cache=True, parallel=True)
def mask_batch(P, A, out):
    for i in nb.prange(P.shape[0]):
        mask_one(P[i], A[i], 0, out[i, 0])
        mask_one(P[i], A[i], 1, out[i, 1])


@nj
def greedy_one(P, A, s, mask):
    """基准对手：能打死就打，否则选期望伤害最高的招；对位太差时换人。"""
    o = 1 - s
    q, b = P[o, A[o, SLOT]], A[o]
    if mask[10] and not mask[:4].any():
        return 10
    best, bv = -1, -1.0
    p = P[s, A[s, SLOT]]
    if p[HP] > 0:
        for k in range(4):
            if mask[k]:
                v = expected_frac(p, A[s], q, b, p[MV0 + k]) + 1e-3
                if v > bv:
                    best, bv = k, v
        if bv > 0.15 or not mask[4:10].any():
            return best
    sb, sv = -1, -1e9
    fresh = np.zeros(AF, np.int32)
    for i in range(6):
        if mask[4 + i]:
            c = P[s, i]
            off = 0.0
            dfn = 0.0
            for k in range(4):
                off = max(off, expected_frac(c, fresh, q, b, c[MV0 + k]))
                dfn = max(dfn, expected_frac(q, b, c, fresh, q[MV0 + k]))
            v = min(off, 1.0) - min(dfn, 1.0)
            if v > sv:
                sb, sv = 4 + i, v
    if p[HP] > 0 and sv < 0.1:
        return best
    return sb


@nb.njit(cache=True, parallel=True)
def greedy_batch(P, A, side, mask, out):
    for i in nb.prange(P.shape[0]):
        out[i] = greedy_one(P[i], A[i], side, mask[i, side])


@nb.njit(cache=True, parallel=True)
def random_batch(mask, side, out):
    for i in nb.prange(mask.shape[0]):
        c = 0
        for k in range(NACT):
            if mask[i, side, k]:
                c += 1
                if np.random.random() * c < 1.0:
                    out[i] = k


@nj
def _has(m, e0, e1=-1):
    for j in range(NE):
        if EFFS[m, j, 0] == e0 or (e1 >= 0 and EFFS[m, j, 0] == e1):
            return True
    return False


@nj
def _threat(p, a, q, b):
    """p 方最狠的一招大概打掉 q 当前剩余体力的几成。"""
    v = 0.0
    if q[HP] <= 0:
        return v
    for k in range(4):
        if p[MV0 + k] > 0 and p[PP0 + k] > 0:
            v = max(v, expected_frac(p, a, q, b, p[MV0 + k]))
    return v * q[MHP] / q[HP]


@nj
def expert_one(P, A, S, s, mask):
    """照天梯录像写的对手：先手收割、起跳强化、消强、自爆送强化、回血、控制、按克制换宠；都不合适时按 greedy_one。"""
    o = 1 - s
    if mask[10] and not mask[:4].any():
        return 10
    p, a = P[s, A[s, SLOT]], A[s]
    q, b = P[o, A[o, SLOT]], A[o]
    if p[HP] <= 0 or q[HP] <= 0:
        return greedy_one(P, A, s, mask)
    inc = _threat(q, b, p, a)
    hp = p[HP] / p[MHP]
    fast = p[SPE] * stage_mult(a[ST + 4]) > q[SPE] * stage_mult(b[ST + 4])
    foe_up = 0
    for i in range(6):
        foe_up += max(0, b[ST + i])
    foe_clear = False
    for k in range(4):
        m = q[MV0 + k]
        if m > 0 and q[PP0 + k] > 0 and _has(m, 33, 85):
            foe_clear = True
    bench = alive_count(P, s) > 1
    kill, kv = -1, -1.0
    clr = boost = rest = ctl = gift = -1
    bv = 0.0
    dot, dv, best = -1, 0.15, 0.0
    for k in range(4):
        if not mask[k]:
            continue
        m = p[MV0 + k]
        best = max(best, expected_frac(p, a, q, b, m))
        w = dot_frac(q, b, m)
        if w > dv and MOVES[m, M_POW] < 60:
            dot, dv = k, w
        f = expected_frac(p, a, q, b, m) * q[MHP] / q[HP]
        if f >= 1.0:
            v = (10.0 if MOVES[m, M_PRI] > 0 and not fast else 0.0) + MOVES[m, M_ACC] / 100.0
            if v > kv:
                kill, kv = k, v
        if _has(m, 33, 85):
            clr = k
        if _has(m, 59, 71):
            gift = k
        if MOVES[m, M_CAT] != 4:
            continue
        if _has(m, 43, 1635):
            rest = k
        if MOVES[m, M_CTL] == 1 or _has(m, 10, 15) or _has(m, 16, 22) or _has(m, 94):
            ctl = k
        g = 0.0
        for j in range(NE):
            if EFFS[m, j, 0] == 4 and EFFS[m, j, 3] > 0 and a[ST + EFFS[m, j, 1]] < 2:
                i = EFFS[m, j, 1]
                w = 1.0 if i in (0, 2) else (0.8 if i == 4 and not fast else 0.4)
                g += w * EFFS[m, j, 3] * EFFS[m, j, 2] / 100.0
        if g > bv:
            boost, bv = k, g
    first_k = kill >= 0 and (fast or MOVES[p[MV0 + kill], M_PRI] > 0)
    if first_k or (kill >= 0 and inc < 1.0):
        return kill
    r = np.random.random()
    if clr >= 0 and foe_up >= 2 and (inc < 1.0 or fast):
        return clr
    if gift >= 0 and bench and (fast or inc < 1.0) and (hp < 0.4 or inc >= 0.6 or r < 0.3):
        return gift
    if dot >= 0 and (inc < 1.0 or fast) and dv > 0.5 * best and r < 0.8:      # 先挂持续扣血再打
        return dot
    if boost >= 0 and (inc < 0.5 or (inc < 0.95 and fast)) and r < (0.4 if foe_clear else 0.85):
        return boost
    if rest >= 0 and hp < 0.55 and inc < 1.0 and inc * hp < 0.45:
        return rest
    if ctl >= 0 and not has_status(b) and S[s, FAILCNT] == 0 and (inc < 1.0 or fast) and r < 0.6:
        return ctl
    if (inc >= 1.0 or foe_up >= 3) and bench and r < 0.7:      # 站着必死：换一只扛得住又打得动的
        fresh = np.zeros(AF, np.int32)
        sb, sv = -1, 0.15
        for i in range(6):
            if mask[4 + i]:
                c = P[s, i]
                v = min(_threat(c, fresh, q, b), 1.0) - _threat(q, b, c, fresh)
                for k in range(4):
                    if c[MV0 + k] > 0 and foe_up >= 2 and _has(c[MV0 + k], 33, 85):
                        v += 0.6
                if v > sv:
                    sb, sv = 4 + i, v
        if sb >= 0:
            return sb
    if kill >= 0:
        return kill
    return greedy_one(P, A, s, mask)


@nb.njit(cache=True, parallel=True)
def expert_batch(P, A, S, side, mask, out):
    for i in nb.prange(P.shape[0]):
        out[i] = expert_one(P[i], A[i], S[i], side, mask[i, side])

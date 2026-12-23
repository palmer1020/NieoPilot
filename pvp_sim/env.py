"""批量环境：重置、走步、观测。隐藏信息：对方没上过场的精灵、没用过的技能都看不到。"""
from __future__ import annotations

import numba as nb
import numpy as np

from . import engine as E
from . import teams

NT = 16                      # 单属性个数
MFEAT = 35                   # 每个技能的特征数
PFEAT = 9 + NT               # 每只精灵的基本特征数
VFEAT = 40                   # 每方场上状态特征数
OBS_PET = 1 + PFEAT + 4 * MFEAT

# 双属性拆成多热
_TM = np.zeros((len(E.DATA["types"]), NT), np.float32)
for _i, _n in enumerate(E.DATA["types"]):
    for _t in _n.split("·"):
        if _t and E.RAW_TYPE.get(_t, 99) <= NT:
            _TM[_i, E.RAW_TYPE[_t] - 1] = 1

_GROUP = {4: 0, 53: 0, 58: 0, 32: 0, 65: 0, 42: 0, 90: 0, 79: 0, 5: 1, 54: 1, 43: 2, 57: 2, 77: 2, 1: 2, 101: 2,
          105: 2, 201: 2, 1635: 2, 33: 3, 85: 3, 3: 4, 47: 4, 48: 4, 63: 4, 10: 5, 15: 5, 16: 5, 22: 5, 94: 5,
          75: 5, 11: 6, 12: 6, 14: 6, 13: 6, 60: 6, 76: 6, 74: 6, 52: 7, 46: 7, 78: 7, 106: 7, 86: 7, 49: 8,
          50: 8, 44: 8, 68: 8, 20: 9, 6: 9, 72: 9, 80: 9, 59: 9, 71: 9, 36: 10, 21: 11, 34: 11, 73: 11, 39: 12}
_MS = np.zeros((len(E.MOVES), 13 + 6 + 8), np.float32)
for _i in range(1, len(E.MOVES)):
    _m = E.MOVES[_i]
    for _e in E.EFFS[_i]:
        if _e[0] in _GROUP:
            _MS[_i, _GROUP[_e[0]]] = 1
        if _e[0] == 4 and 0 <= _e[1] < 6:
            _MS[_i, 13 + _e[1]] = _e[2] / 100 * _e[3] / 2
    _MS[_i, 19:] = [_m[E.M_CAT] == 1, _m[E.M_CAT] == 2, _m[E.M_CAT] == 4, _m[E.M_POW] / 150,
                    1.2 if _m[E.M_MUST] else _m[E.M_ACC] / 100, _m[E.M_PRI] / 3, _m[E.M_PP] / 20,
                    _m[E.M_FAIL] > 0]
TM, MS = _TM, _MS


@E.nj
def _pet_obs(P, A, SEEN, MSEEN, s, i, own, out):
    p = P[s, i]
    o = 1 - s
    q, b = P[o, A[o, E.SLOT]], A[o]
    act = A[s, E.SLOT] == i
    if p[E.MHP] == 0 or (not own and SEEN[s, i] == 0):
        return
    out[0] = 1
    k = 1
    out[k] = p[E.HP] / p[E.MHP]
    out[k + 1] = p[E.HP] > 0
    out[k + 2] = act
    out[k + 3] = p[E.MHP] / 400
    for j in range(5):
        out[k + 4 + j] = p[E.ATK + j] / 300
    for j in range(NT):
        out[k + 9 + j] = TM[p[E.PTYPE], j]
    k += PFEAT
    a = A[s] if act else np.zeros(E.AF, np.int32)
    for j in range(4):
        m = p[E.MV0 + j]
        if m == 0 or (not own and MSEEN[s, i, j] == 0):
            continue
        w = k + j * MFEAT
        out[w] = 1
        out[w + 1] = p[E.PP0 + j] / max(1, E.MOVES[m, E.M_PP])
        out[w + 2] = p[E.PP0 + j] > 0
        f = E.expected_frac(p, a, q, b, m)
        out[w + 3] = min(f, 2.0)
        out[w + 4] = f * q[E.MHP] >= q[E.HP] and f > 0
        out[w + 5] = E.TYPE_EFF[E.MOVES[m, E.M_TYPE], E.cur_type(q, b)] if E.MOVES[m, E.M_CAT] != 4 else 0
        out[w + 6] = E.STAB[E.MOVES[m, E.M_TYPE], p[E.PTYPE]] > 1
        for z in range(MS.shape[1]):
            out[w + 7 + z] = MS[m, z]
        out[w + MFEAT - 1] = E.dot_frac(q, b, m)


@E.nj
def _vol(A, S, s, out):
    a = A[s]
    for i in range(6):
        out[i] = a[E.ST + i] / 3
    n = 6
    for i in range(E.PAR, E.SEED + 1):
        out[n] = a[i] / 3
        n += 1
    for i in (E.CRITALL, E.CRIT1, E.PHALF, E.SHALF, E.NOSTAT, E.NODROP, E.EVADE, E.BLOCK, E.ENDURE, E.DMGUP,
              E.DMGDN, E.REFL, E.REGEN, E.FIXD, E.MUST, E.DOOM, E.PHMISS, E.SPMISS, E.STMISS, E.FULLHEAL):
        out[n] = min(a[i], 5) / 3
        n += 1
    out[n] = a[E.SHIELD] / 100
    out[n + 1] = S[s, E.FAILCNT] / 2
    out[n + 2] = S[s, E.FAILKIND] == 1
    out[n + 3] = S[s, E.FAILKIND] == 2


@nb.njit(cache=True, parallel=True)
def observe(P, A, S, G, SEEN, MSEEN, side, full, pets, vol):
    """pets[n,12,OBS_PET]: 前 6 只自己、后 6 只对方；full=True 时给出对方全部信息（只给 critic 用）。"""
    pets[:] = 0
    vol[:] = 0
    for i in nb.prange(P.shape[0]):
        o = 1 - side
        for j in range(6):
            _pet_obs(P[i], A[i], SEEN[i], MSEEN[i], side, j, True, pets[i, j])
            _pet_obs(P[i], A[i], SEEN[i], MSEEN[i], o, j, full, pets[i, 6 + j])
        _vol(A[i], S[i], side, vol[i, :VFEAT])
        _vol(A[i], S[i], o, vol[i, VFEAT:2 * VFEAT])
        vol[i, 2 * VFEAT] = G[i, 0] / 50
        mine = P[i, side, A[i, side, E.SLOT]]
        his = P[i, o, A[i, o, E.SLOT]]
        s1 = mine[E.SPE] * E.stage_mult(A[i, side, E.ST + 4])
        s2 = his[E.SPE] * E.stage_mult(A[i, o, E.ST + 4])
        vol[i, 2 * VFEAT + 1] = 1.0 if s1 > s2 else -1.0 if s1 < s2 else 0.0
        for z, s in ((0, side), (1, o)):              # 自爆后留给下一只的加成
            vol[i, 2 * VFEAT + 3 + 2 * z] = S[i, s, E.ENTER_BOOST] >= 100
            vol[i, 2 * VFEAT + 4 + 2 * z] = S[i, s, E.ENTER_BOOST] == 2
        vol[i, 2 * VFEAT + 2] = E.alive_count(P[i], side) / 6 - E.alive_count(P[i], o) / 6


VDIM = 2 * VFEAT + 7


@nb.njit(cache=True, parallel=True)
def potential(P, out):
    """0 号方的局面分：存活数和体力差，用来做奖励塑形。"""
    for i in nb.prange(P.shape[0]):
        out[i] = (E.hp_sum(P[i], 0) - E.hp_sum(P[i], 1)
                  + E.alive_count(P[i], 0) - E.alive_count(P[i], 1)) / 12


class Batch:
    def __init__(self, n: int, sampler, seed: int = 0):
        """sampler(k) -> (k,2,6) 的精灵序号；第 0 只首发。-1 表示空位。"""
        self.n, self.sampler = n, sampler
        self.P = np.zeros((n, 2, 6, E.PF), np.int32)
        self.A = np.zeros((n, 2, E.AF), np.int32)
        self.S = np.zeros((n, 2, E.SF), np.int32)
        self.G = np.zeros((n, 1), np.int32)
        self.SEEN = np.zeros((n, 2, 6), np.int8)
        self.MSEEN = np.zeros((n, 2, 6, 4), np.int8)
        self.team = np.zeros((n, 2, 6), np.int64)
        self.done = np.zeros(n, np.bool_)
        self.res = np.zeros(n, np.int32)
        self.mask = np.zeros((n, 2, E.NACT), np.bool_)
        self._pot = np.zeros(n)
        E.seed(seed)
        self.reset(np.ones(n, bool))

    def reset(self, which):
        idx = np.nonzero(which)[0]
        if len(idx):
            t = self.sampler(len(idx))
            self.team[idx] = t
            self.P[idx] = np.where(t[..., None] >= 0, teams.ROWS[np.maximum(t, 0)], 0)
            self.A[idx], self.S[idx], self.G[idx], self.SEEN[idx], self.MSEEN[idx] = 0, 0, 0, 0, 0
            self.SEEN[idx, :, 0] = 1
        E.mask_batch(self.P, self.A, self.mask)

    def obs(self, side, full=False):
        p = np.empty((self.n, 12, OBS_PET), np.float32)
        v = np.empty((self.n, VDIM), np.float32)
        observe(self.P, self.A, self.S, self.G, self.SEEN, self.MSEEN, side, full, p, v)
        return p, v

    def pot(self):
        potential(self.P, self._pot)
        return self._pot.copy()

    def step(self, acts):
        E.step_batch(self.P, self.A, self.S, self.G, self.SEEN, self.MSEEN, acts, self.done, self.res)
        return self.done.copy(), self.res.copy()

    def greedy(self, side):
        out = np.zeros(self.n, np.int64)
        E.greedy_batch(self.P, self.A, side, self.mask, out)
        return out

    def expert(self, side):
        out = np.zeros(self.n, np.int64)
        E.expert_batch(self.P, self.A, self.S, side, self.mask, out)
        return out

    def random(self, side):
        out = np.zeros(self.n, np.int64)
        E.random_batch(self.mask, side, out)
        return out

"""固定首发和几只必带的，挑剩下的位置：全部候选拿录像里的真实阵容当对手，逐轮淘汰。

python -m pvp_sim.tools.fill_team --policy pvp_sim/runs/v4/policy.npz --keep 杰洛恩 秘境卡鲁耶克 --out pvp_sim/runs/v4/fill.json
--keep 第一只固定首发。开打复用 meta.play 和 round_robin.play_expert，两种开法取平均。
"""
import argparse
import itertools
import json
from pathlib import Path

import jax
import numpy as np

from pvp_sim import net, teams
from pvp_sim.meta import play
from pvp_sim.tools.round_robin import play_expert


TY = np.array([[teams.E.DATA["eff"][a][q["type"]] for a in range(1, 17)] for q in teams.PETS])   # 16 个单系打每只的倍率


def linked(t) -> bool:
    """联防：每个怕的系都有队友抗；被同一系克的只数最多比能抗的多一只。"""
    weak, res = (TY[list(t)] > 1).sum(0), (TY[list(t)] < 1).sum(0)
    return bool(((weak == 0) | ((res > 0) & (weak <= res + 1))).all())


def covered(m, j) -> bool:
    """每个怕的系至少一只能接，第 j 个系至少两只能接、且怕它的不超过三只。"""
    weak, res = (m > 1).sum(0), (m < 1).sum(0)
    return bool(((weak == 0) | (res > 0)).all() and res[j] >= 2 and weak[j] <= 3)


def score(p, T, games, seed, foes=None):
    """每套对每个真实阵容各打 games 局，返回 (AI 开, 陪练开) 的胜率表 [2, 阵容, 对手]。"""
    foes = teams.REAL if foes is None else foes
    n, m = len(T), len(foes)
    A = np.repeat(T, m * games, 0)
    B = np.tile(np.repeat(foes, games, 0), (n, 1))
    out = []
    for who in (0, 1):
        r = np.zeros(len(A))
        for k in range(0, len(A), 2048):
            i = np.arange(k, k + 2048) % len(A)          # 补满一批，避免反复编译
            x = play(p, A[i], B[i], seed + k, jax.random.PRNGKey(seed + k)) if who == 0 else play_expert(A[i], B[i], seed + k)
            r[i] = x
        out.append(r.reshape(n, m, games).mean(2))
    return np.array(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy", required=True)
    ap.add_argument("--keep", nargs="+", required=True)
    ap.add_argument("--cap", type=int, default=32)
    ap.add_argument("--start", type=int, default=1500)
    ap.add_argument("--least", type=int, default=0)      # 总星数下限，默认上限减 2
    ap.add_argument("--double", default="")              # 这个系至少要两只能接；其余怕的系至少一只
    ap.add_argument("--link", action="store_true")       # 只留属性上能互相接应的组合
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    p = net.load(a.policy)
    rng = np.random.default_rng(0)
    keep = [teams.BY_NAME[x] for x in a.keep]
    pool = [i for i in np.nonzero(teams.LADDER)[0] if i not in keep]
    allc = [c for c in itertools.combinations(pool, 6 - len(keep))
            if (a.least or a.cap - 2) <= teams.COST[list(c) + keep].sum() and teams.legal(keep + list(c), a.cap)]
    if a.double:
        j = teams.E.DATA["types"].index(a.double) - 1
        allc = [c for c in allc if covered(TY[keep + list(c)], j)]
    if a.link:
        allc = [c for c in allc if linked(keep + list(c))]
    print("合法组合", len(allc), flush=True)
    T = np.array([keep + list(rng.permutation(allc[k])) for k in rng.choice(len(allc), min(a.start, len(allc)), replace=False)])
    # 第一轮之后按「前几名里常出现的精灵」补一批没抽到的组合，再逐轮加局数淘汰
    s = score(p, T, 1, 1).mean((0, 2))
    top = T[np.argsort(-s)[:len(T) // 10]]
    good = np.bincount(top[:, len(keep):].ravel(), minlength=len(teams.PETS)) / np.maximum(
        np.bincount(T[:, len(keep):].ravel(), minlength=len(teams.PETS)), 1)
    sc = np.array([np.log(good[list(c)] + .02).sum() for c in allc])
    extra = np.array([keep + list(allc[k]) for k in np.argsort(-sc)[:a.start // 2]])
    T = np.unique(np.concatenate([T[np.argsort(-s)[:a.start // 4]], extra]), axis=0)
    for games, left in ((3, 120), (12, 24), (120, 24)):
        r = score(p, T, games, games * 1000)
        o = np.argsort(-r.mean((0, 2)))[:left]
        T, r = T[o], r[:, o]
        print(games, "局", [teams.NAME[i] for i in T[0]], r[:, 0].mean(1).round(3), flush=True)
    rows = [dict(team=[teams.NAME[i] for i in t], stars=int(teams.COST[t].sum()), ai=round(float(r[0, k].mean()), 3),
                 bot=round(float(r[1, k].mean()), 3), worst=round(float(r[:, k].mean(0).min()), 3),
                 foes=r[:, k].mean(0).round(2).tolist()) for k, t in enumerate(T)]
    Path(a.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    for x in rows[:12]:
        print(x["team"], x["stars"], x["ai"], x["bot"], x["worst"])


if __name__ == "__main__":
    main()

"""把几遍选阵容的结果放在一起打循环赛，看哪套换个打法的人来打也强。

python -m pvp_sim.tools.round_robin --policy pvp_sim/runs/v2/policy.npz --out pvp_sim/runs/v2/round_robin.json pvp_sim/runs/v2/meta_cap35_s*.json
"""
import argparse
import json
from pathlib import Path

import jax
import numpy as np

from pvp_sim import engine as E, net, teams
from pvp_sim.env import Batch
from pvp_sim.meta import nash, play

REAL = [["奇吉克尔", "巴斯特", "魔焰猩猩", "盖亚", "鲁斯王", "克尔加德"]]     # 排位日记 56，1119 到 1205 分


def play_expert(t0, t1, seed):
    """双方都用照天梯打法写的陪练来开。"""
    n = len(t0)
    pairs = np.stack([t0, t1], 1)
    b = Batch(n, lambda k: pairs[:k], seed)
    r, fin = np.zeros(n), np.zeros(n, bool)
    for _ in range(160):
        d, rr = b.step(np.stack([b.expert(0), b.expert(1)], 1))
        r[d & ~fin] = rr[d & ~fin]
        fin |= d
        if fin.all():
            break
        E.mask_batch(b.P, b.A, b.mask)
    return (r + 1) / 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--policy", required=True)
    ap.add_argument("--games", type=int, default=200)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    names = [t["team"] for f in a.files for t in json.loads(Path(f).read_text(encoding="utf-8"))["teams"][:a.top]] + REAL
    T = np.array([[teams.BY_NAME[x] for x in t] for t in names])
    n = len(T)
    p = net.load(a.policy)
    key = jax.random.PRNGKey(0)
    ij = np.array([(i, j) for i in range(n) for j in range(i)])
    gi = np.repeat(ij, a.games, 0)
    gi = np.concatenate([gi, gi[:-len(gi) % 2048]])
    out = {}
    for who in ("AI", "陪练"):
        W, N = np.zeros((n, n)), np.zeros((n, n))
        for k in range(0, len(gi), 2048):
            i, j = gi[k:k + 2048].T
            key, kk = jax.random.split(key)
            r = play(p, T[i], T[j], k, kk) if who == "AI" else play_expert(T[i], T[j], k)
            np.add.at(W, (i, j), r)
            np.add.at(W, (j, i), 1 - r)
            np.add.at(N, (i, j), 1)
            np.add.at(N, (j, i), 1)
        M = np.where(N > 0, W / np.maximum(N, 1), .5)
        out[who] = (M.sum(1) - .5) / (n - 1), nash(M), np.where(np.eye(n) > 0, 1, M).min(1)
    rows = [dict(team=names[i], stars=int(teams.COST[T[i]].sum()), ai=round(float(out["AI"][0][i]), 3),
                 bot=round(float(out["陪练"][0][i]), 3), nash=round(float(out["AI"][1][i]), 3),
                 worst=round(float(out["AI"][2][i]), 3), real=i == n - 1) for i in range(n)]
    rows.sort(key=lambda r: -(r["ai"] + r["bot"]))
    Path(a.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("两种开法名次相关", np.corrcoef(out["AI"][0], out["陪练"][0])[0, 1].round(2))
    for k, r in enumerate(rows, 1):
        print(k, r)


if __name__ == "__main__":
    main()

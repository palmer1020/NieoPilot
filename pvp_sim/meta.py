"""选阵容：阵容互打出胜率表，求零和均衡，再不断往池子里加能打赢当前均衡的新阵容（双重预言机）。

python -m pvp_sim.meta --policy pvp_sim/runs/v1/policy.npz --cap 35 --minutes 5
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import jax
import numpy as np

from . import engine as E, net, teams
from .env import Batch


def play(p, t0, t1, seed, key):
    """逐对开打，返回 0 号方得分（胜 1 平 0.5 负 0）。"""
    n = len(t0)
    pairs = np.stack([t0, t1], 1)
    b = Batch(n, lambda k: pairs[:k], seed)
    r, fin = np.zeros(n), np.zeros(n, bool)
    for _ in range(160):
        key, k1, k2 = jax.random.split(key, 3)
        a = [np.asarray(net.act(p, k, *b.obs(s), b.mask[:, s])[0]) for s, k in ((0, k1), (1, k2))]
        d, rr = b.step(np.stack(a, 1))
        r[d & ~fin] = rr[d & ~fin]
        fin |= d
        if fin.all():
            break
        E.mask_batch(b.P, b.A, b.mask)
    return (r + 1) / 2


def nash(M, iters=20000):
    """零和对称博弈的均衡（regret matching+，取平均策略）。M[i,j]=i 对 j 的胜率。"""
    G = M - 0.5
    n = len(G)
    R, avg = np.zeros(n), np.zeros(n)
    x = np.ones(n) / n
    for t in range(1, iters + 1):
        u = G @ x
        R = np.maximum(R + u - x @ u, 0)
        x = R / R.sum() if R.sum() > 0 else np.ones(n) / n
        avg += t * x
    return avg / avg.sum()


def mutate(rng, t, cap, allow):
    while True:
        x = t.copy()
        for i in rng.choice(6, rng.integers(1, 3), replace=False):
            x[i] = rng.choice(allow)
        if rng.random() < 0.3:
            i, j = rng.choice(6, 2, replace=False)
            x[i], x[j] = x[j], x[i]
        if len(set(x)) == 6 and teams.legal(x, cap):
            return x


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy", required=True)
    ap.add_argument("--cap", type=int, default=35)
    ap.add_argument("--minutes", type=float, default=5)
    ap.add_argument("--start", type=int, default=16)
    ap.add_argument("--cand", type=int, default=64)
    ap.add_argument("--games", type=int, default=32)
    ap.add_argument("--all", action="store_true")     # 默认只用配招可靠的天梯精灵，加上则全部精灵都能选
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    p = net.load(a.policy)
    rng = np.random.default_rng(a.seed)
    key = jax.random.PRNGKey(a.seed)
    B = 2048
    # 起始池：随机阵容先海选
    w = np.ones(len(teams.PETS)) if a.all else teams.LADDER.astype(float)
    allow = np.nonzero(w)[0]
    c = teams.random_teams(rng, 256, a.cap, weights=w / w.sum())
    s = np.zeros(256)
    for k in range(3):
        key, kk = jax.random.split(key)
        s += play(p, np.repeat(c, 8, 0), c[rng.integers(0, 256, B)], int(rng.integers(1 << 30)), kk).reshape(256, 8).mean(1)
    pool = [c[i] for i in np.argsort(-s)[:a.start]]
    pool += [t for t in teams.REAL if teams.legal(t, a.cap)]     # 录像里的真实阵容也进池子，选出来的要打得过它们
    W = np.zeros((0, 0))
    N = np.zeros((0, 0))
    t0 = time.time()
    rounds = 0
    while True:
        # 补齐胜率表：每对至少 2*games 场
        n = len(pool)
        W2, N2 = np.zeros((n, n)), np.zeros((n, n))
        W2[:len(W), :len(W)], N2[:len(N), :len(N)] = W, N
        W, N = W2, N2
        todo = [(i, j) for i in range(n) for j in range(i) if N[i, j] == 0]
        gi = np.repeat(np.array(todo), 2 * a.games, 0)
        pad = -len(gi) % B
        gi = np.concatenate([gi, gi[rng.integers(0, len(gi), pad)]]) if len(gi) else gi
        P = np.array(pool)
        for k in range(0, len(gi), B):
            key, kk = jax.random.split(key)
            i, j = gi[k:k + B].T
            r = play(p, P[i], P[j], int(rng.integers(1 << 30)), kk)
            np.add.at(W, (i, j), r)
            np.add.at(W, (j, i), 1 - r)
            np.add.at(N, (i, j), 1)
            np.add.at(N, (j, i), 1)
        M = np.where(N > 0, W / np.maximum(N, 1), 0.5)
        x = nash(M)
        if time.time() - t0 > a.minutes * 60:
            break
        # 找能打赢当前均衡的新阵容：先粗筛再复赛，避免只是运气好
        base = [pool[i] for i in rng.choice(n, a.cand, p=x)]
        cand = np.array([mutate(rng, t, a.cap, allow) for t in base])
        key, k1, k2 = jax.random.split(key, 3)
        g = B // a.cand
        s1 = play(p, np.repeat(cand, g, 0), P[rng.choice(n, B, p=x)], int(rng.integers(1 << 30)), k1).reshape(-1, g).mean(1)
        top = np.argsort(-s1)[:8]
        s2 = play(p, np.repeat(cand[top], B // 8, 0), P[rng.choice(n, B, p=x)], int(rng.integers(1 << 30)), k2).reshape(8, -1).mean(1)
        rounds += 1
        for z in np.argsort(-s2)[:2]:
            if s2[z] > 0.52:
                pool.append(cand[top[z]])
        # 池子太大时删掉均衡里用不到、平均胜率又最低的
        if len(pool) > 60:
            worst = np.argsort(x + 1e-3 * M.mean(1))[:10]
            keep = [i for i in range(len(pool)) if i not in set(worst)]
            old = [i for i in keep if i < n]
            pool = [pool[i] for i in keep]
            W, N = W[np.ix_(old, old)], N[np.ix_(old, old)]
        if rounds % 10 == 0:
            print(f"第 {rounds} 轮 池 {len(pool)} 最好新阵容对均衡 {s2.max():.3f}", flush=True)
    order = np.argsort(-x)
    res = [dict(weight=round(float(x[i]), 3), vs_pool=round(float(M[i].mean()), 3), stars=int(teams.COST[pool[i]].sum()),
                team=[teams.NAME[k] for k in pool[i]]) for i in order[:12]]
    use = np.zeros(len(teams.PETS))
    for i in range(len(pool)):
        use[pool[i]] += x[i]
    top = [(teams.NAME[k], int(teams.COST[k]), round(float(use[k]), 3)) for k in np.argsort(-use)[:25]]
    out = Path(a.out or Path(a.policy).with_name(f"meta_cap{a.cap}.json"))
    out.write_text(json.dumps(dict(cap=a.cap, rounds=rounds, teams=res, usage=top), ensure_ascii=False, indent=1),
                   encoding="utf-8")
    for r in res:
        print(r)
    print(top)


if __name__ == "__main__":
    main()

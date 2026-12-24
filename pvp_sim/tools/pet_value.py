"""给每只精灵算「带上它能多赢多少」：随机合法阵容大量对打，按双方带了谁拟合胜率（Bradley-Terry）。

python -m pvp_sim.tools.pet_value --policy pvp_sim/runs/v4/policy.npz --out pvp_sim/runs/v4/pet_value.json
一半对手是录像里的真实阵容；开打复用 meta.play，抽阵容复用 teams.random_teams。
"""
import argparse
import json
from pathlib import Path

import jax
import numpy as np

from pvp_sim import net, teams
from pvp_sim.meta import play
from pvp_sim.tools.round_robin import play_expert


def fit(X, y, ridge=3.0):
    """带岭惩罚的逻辑回归，牛顿法。返回系数和标准误。"""
    w = np.zeros(X.shape[1])
    for _ in range(12):
        q = 1 / (1 + np.exp(-X @ w))
        H = (X * (q * (1 - q))[:, None]).T @ X + ridge * np.eye(len(w))
        w += np.linalg.solve(H, X.T @ (y - q) - ridge * w)
    return w, np.sqrt(np.diag(np.linalg.inv(H)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy", required=True)
    ap.add_argument("--games", type=int, default=60000)
    ap.add_argument("--cap", type=int, default=32)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rng = np.random.default_rng(0)
    ids = np.nonzero(teams.LADDER)[0]
    w = teams.LADDER / teams.LADDER.sum()
    T0 = teams.random_teams(rng, a.games, a.cap, weights=w)
    T1 = teams.random_teams(rng, a.games, a.cap, weights=w)
    T1[::2] = teams.REAL[rng.integers(0, len(teams.REAL), len(T1[::2]))]
    p = net.load(a.policy)
    key = jax.random.PRNGKey(0)
    X = np.zeros((a.games, len(teams.PETS)), np.float32)
    np.add.at(X, (np.arange(a.games)[:, None], T0), 1)
    np.add.at(X, (np.arange(a.games)[:, None], T1), -1)
    X = X[:, ids]
    res = {}
    for who in ("AI", "陪练"):
        y = np.zeros(a.games)
        for k in range(0, a.games, 2000):
            key, kk = jax.random.split(key)
            s = slice(k, k + 2000)
            y[s] = play(p, T0[s], T1[s], k, kk) if who == "AI" else play_expert(T0[s], T1[s], k)
        res[who] = fit(X, y)
    # 系数换算成「在势均力敌的局里多赢几个百分点」；再扣掉同星数的平均水平看性价比
    cost = teams.COST[ids]
    rows = []
    for who in res:
        c = res[who][0] * 25
        res[who] = c, np.polyval(np.polyfit(cost, c, 1), cost), res[who][1] * 25
    used = np.bincount(teams.REAL.ravel(), minlength=len(teams.PETS))[ids]
    for j, i in enumerate(ids):
        rows.append(dict(name=teams.NAME[i], stars=int(cost[j]), real=int(used[j]),
                         **{f"{who}{t}": round(float(v), 1) for who in res for t, v in
                            (("", res[who][0][j]), ("比同星", res[who][0][j] - res[who][1][j]), ("误差", res[who][2][j]))}))
    rows.sort(key=lambda r: -(r["AI"] + r["陪练"]))
    Path(a.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("两种开法相关", np.corrcoef(res["AI"][0], res["陪练"][0])[0, 1].round(2),
          "和真实出场次数相关", np.corrcoef(res["AI"][0], used)[0, 1].round(2), np.corrcoef(res["陪练"][0], used)[0, 1].round(2))
    for r in rows:
        print(r)


if __name__ == "__main__":
    main()

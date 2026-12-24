"""PPO 自我对弈。

python -m pvp_sim.train --minutes 10 --out pvp_sim/runs/v1
两边都用当前策略，其中一部分对局的 1 号方换成历史快照，防止只会打自己。
"""
from __future__ import annotations

import argparse
import json
import time
from functools import partial
from pathlib import Path

import jax
import jax.numpy as jnp
import numpy as np
import optax

from . import engine as E, net, teams
from .env import Batch
from .meta import mutate


def sampler(rng, cap):
    return lambda k: teams.random_teams(rng, 2 * k, cap).reshape(k, 2, 6)


class TeamPool:
    """预先抽一大批合法阵容，重置时直接取，避免拒绝采样拖慢训练。"""

    def __init__(self, seed, cap, n=60000, ladder=0.7):
        """ladder: 多少比例的阵容主要由天梯常用精灵组成，其余从全部精灵里均匀抽。"""
        self.rng = np.random.default_rng(seed)
        w = np.where(teams.LADDER, 30.0, 1.0)
        k = int(n * ladder)
        ext = []                                         # 真实整套阵容和它换一两只的变体，占四分之一
        while len(ext) < n // 4:
            ext.append(mutate(self.rng, teams.REAL[len(ext) // 2 % len(teams.REAL)], cap, np.nonzero(teams.LADDER)[0]))
            ext.append(teams.REAL[len(ext) // 2 % len(teams.REAL)])
        self.t = np.concatenate([np.array(ext), teams.random_teams(self.rng, k, cap, weights=w / w.sum()),
                                 teams.random_teams(self.rng, n - k, cap)])

    def __call__(self, k):
        return self.t[self.rng.integers(0, len(self.t), 2 * k)].reshape(k, 2, 6)


def evaluate(p, opp, pool, n=1500, seed=7, key=jax.random.PRNGKey(5)):
    """双方抽样出招，返回胜率（平局算半场）。opp: 'greedy' / 'expert' / 'random' / 参数。"""
    b = Batch(n, pool, seed)
    r, fin = np.zeros(n), np.zeros(n, bool)
    for t in range(160):
        key, k1, k2 = jax.random.split(key, 3)
        a0 = np.asarray(net.act(p, k1, *b.obs(0), b.mask[:, 0])[0])
        if isinstance(opp, str):
            a1 = getattr(b, opp)(1)
        else:
            a1 = np.asarray(net.act(opp, k2, *b.obs(1), b.mask[:, 1])[0])
        d, rr = b.step(np.stack([a0, a1], 1))
        r[d & ~fin] = rr[d & ~fin]
        fin |= d
        if fin.all():
            break
        E.mask_batch(b.P, b.A, b.mask)
    return float((r + 1).mean() / 2)


def loss_fn(p, mb, clip, ent, vc):
    lp_all = jax.nn.log_softmax(net.logits(p, mb["pets"], mb["vol"], mb["mask"]))
    lp = jnp.take_along_axis(lp_all, mb["a"][:, None], 1)[:, 0]
    w = mb["w"]
    adv = mb["adv"]
    n = jnp.maximum(w.sum(), 1)
    mu = (adv * w).sum() / n
    adv = (adv - mu) / jnp.sqrt((((adv - mu) ** 2) * w).sum() / n + 1e-8)
    ratio = jnp.exp(lp - mb["lp"])
    pg = -jnp.minimum(ratio * adv, jnp.clip(ratio, 1 - clip, 1 + clip) * adv)
    H = -(jnp.exp(lp_all) * jnp.where(mb["mask"], lp_all, 0)).sum(-1)
    v = net.value(p, mb["full"], mb["vol"])
    vl = (v - mb["ret"]) ** 2
    return ((pg - ent * H) * w).sum() / n + vc * vl.mean(), ((H * w).sum() / n, vl.mean())


def clone(p, pool, minutes, teacher="expert", n=1024, lr=1e-3, seed=3):
    """先模仿现成打法热身，再开始自我对弈，省掉从零乱打的阶段。"""
    b = Batch(n, pool, seed)
    opt = optax.adam(lr)
    st = opt.init(p)

    @jax.jit
    def upd(p, st, pets, vol, mask, a):
        def f(p):
            lp = jax.nn.log_softmax(net.logits(p, pets, vol, mask))
            return -jnp.take_along_axis(lp, a[:, None], 1).mean()
        x, g = jax.value_and_grad(f)(p)
        u, st = opt.update(g, st)
        return optax.apply_updates(p, u), st, x
    t0 = time.time()
    x = 0.0
    while time.time() - t0 < minutes * 60:
        a0, a1 = getattr(b, teacher)(0), getattr(b, teacher)(1)
        for s, y in ((0, a0), (1, a1)):
            p, st, x = upd(p, st, *b.obs(s), b.mask[:, s], y)
        rnd = np.random.random((n, 2)) < 0.15               # 掺点随机，见到更多局面
        d, _ = b.step(np.where(rnd, np.stack([b.random(0), b.random(1)], 1), np.stack([a0, a1], 1)))
        b.reset(d)
    print("clone loss", float(x), flush=True)
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=10)
    ap.add_argument("--envs", type=int, default=512)
    ap.add_argument("--horizon", type=int, default=32)
    ap.add_argument("--cap", type=int, default=35)
    ap.add_argument("--lr", type=float, default=5e-4)
    ap.add_argument("--ent", type=float, default=0.05)      # 论文建议 0.05–0.2，随训练降到一半
    ap.add_argument("--gamma", type=float, default=0.995)
    ap.add_argument("--lam", type=float, default=0.9)
    ap.add_argument("--shape", type=float, default=0.5)
    ap.add_argument("--old", type=float, default=0.25)      # 对历史快照的对局比例
    ap.add_argument("--expert", type=float, default=0)      # 对「照天梯打法写的对手」的对局比例
    ap.add_argument("--eval_every", type=int, default=25)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--clone", type=float, default=0)       # 先模仿 teacher 几分钟
    ap.add_argument("--teacher", default="expert")
    ap.add_argument("--init", default="")
    ap.add_argument("--out", default="pvp_sim/runs/v1")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    pool, evalpool = TeamPool(a.seed, a.cap), TeamPool(999, a.cap, 6000)
    b = Batch(a.envs, pool, a.seed)
    p = net.load(a.init) if a.init else net.init(a.seed)
    if a.clone:
        p = clone(p, pool, a.clone, a.teacher)
        print("after clone", evaluate(p, a.teacher, evalpool, 1500), flush=True)
    opt = optax.chain(optax.clip_by_global_norm(0.5), optax.inject_hyperparams(optax.adam)(learning_rate=a.lr, eps=1e-5))
    os_ = opt.init(p)

    @partial(jax.jit, static_argnums=())
    def upd(p, os_, mb, ent):
        (_, aux), g = jax.value_and_grad(loss_fn, has_aux=True)(p, mb, 0.2, ent, 0.5)
        u, os_ = opt.update(g, os_, p)
        return optax.apply_updates(p, u), os_, aux

    n, T = a.envs, a.horizon
    nold = int(n * a.old)
    nexp = nold + int(n * a.expert)
    snaps = [p]
    key = jax.random.PRNGKey(a.seed)
    rng = np.random.default_rng(a.seed)
    log = []
    t0 = time.time()
    it = steps = 0
    old = p
    pot = b.pot()
    while time.time() - t0 < a.minutes * 60:
        frac = (time.time() - t0) / (a.minutes * 60)
        buf = {k: [] for k in ("pets", "vol", "full", "mask", "a", "lp", "v", "r", "d", "w")}
        if it % 5 == 0:
            old = snaps[rng.integers(0, len(snaps))]
        for _ in range(T):
            o = [b.obs(s) for s in (0, 1)]
            # 价值网络看得到对方全部信息，只在训练时用
            pets = np.concatenate([o[0][0], o[1][0]])
            vol = np.concatenate([o[0][1], o[1][1]])
            full = np.concatenate([b.obs(0, True)[0], b.obs(1, True)[0]])
            mask = np.concatenate([b.mask[:, 0], b.mask[:, 1]])
            key, k1, k2 = jax.random.split(key, 3)
            ac, lp = map(np.array, net.act(p, k1, pets, vol, mask))
            if nold:
                ac[n:n + nold] = np.asarray(net.act(old, k2, pets[n:n + nold], vol[n:n + nold], mask[n:n + nold])[0])
            if nexp > nold:
                ac[n + nold:n + nexp] = b.expert(1)[nold:nexp]
            v = np.asarray(net.value_jit(p, full, vol))
            w = (mask.sum(1) > 1).astype(np.float32)        # 只有一个合法动作的步不算策略损失
            w[n:n + nexp] = 0
            d, r = b.step(np.stack([ac[:n], ac[n:]], 1))
            np2 = np.where(d, 0.0, b.pot())
            rew = r * d + a.shape * (a.gamma * np2 - pot)
            b.reset(d)
            pot = b.pot()
            for k, x in zip(buf, (pets, vol, full, mask, ac, lp, v, np.concatenate([rew, -rew]).astype(np.float32),
                                  np.concatenate([d, d]), w)):
                buf[k].append(x)
        full = np.concatenate([b.obs(0, True)[0], b.obs(1, True)[0]])
        vol = np.concatenate([b.obs(0)[1], b.obs(1)[1]])
        nv = np.asarray(net.value_jit(p, full, vol))
        buf = {k: np.stack(x) for k, x in buf.items()}
        adv = np.zeros_like(buf["v"])
        g = 0
        for t in reversed(range(T)):
            nd = 1 - buf["d"][t]
            g = buf["r"][t] + a.gamma * nv * nd - buf["v"][t] + a.gamma * a.lam * nd * g
            adv[t], nv = g, buf["v"][t]
        buf["adv"], buf["ret"] = adv, adv + buf["v"]
        flat = {k: buf[k].reshape((-1,) + buf[k].shape[2:]) for k in
                ("pets", "vol", "full", "mask", "a", "lp", "w", "adv", "ret")}
        ent = a.ent * (1 - 0.5 * frac)
        os_[1].hyperparams["learning_rate"] = jnp.asarray(a.lr * (1 - 0.8 * frac))
        N = len(flat["a"])
        for _ in range(2):
            perm = rng.permutation(N)
            for i in range(0, N - 4095, 4096):
                j = perm[i:i + 4096]
                p, os_, aux = upd(p, os_, {k: x[j] for k, x in flat.items()}, ent)
        it += 1
        steps += n * T
        if it % 10 == 0:
            snaps.append(p)
            if len(snaps) > 20:
                snaps.pop(rng.integers(1, 10))
        if it % a.eval_every == 0:
            row = dict(it=it, min=round((time.time() - t0) / 60, 2), turns=steps, ent=round(float(aux[0]), 3),
                       vloss=round(float(aux[1]), 3), greedy=evaluate(p, "greedy", evalpool, 800),
                       expert=evaluate(p, "expert", evalpool, 800),
                       first=evaluate(p, snaps[0], evalpool, 800))
            log.append(row)
            print(json.dumps(row), flush=True)
            net.save(out / "policy.npz", p)
            (out / "log.json").write_text(json.dumps(log))
    net.save(out / "policy.npz", p)
    fin = dict(turns=steps, greedy=evaluate(p, "greedy", evalpool, 4000), expert=evaluate(p, "expert", evalpool, 4000), random=evaluate(p, "random", evalpool, 2000))
    print("final", json.dumps(fin), flush=True)
    (out / "log.json").write_text(json.dumps(log + [dict(final=fin)]))


if __name__ == "__main__":
    main()

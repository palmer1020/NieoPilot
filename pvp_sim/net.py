"""策略/价值网络（JAX，纯函数）。每只精灵共用一个编码器，动作头逐个技能、逐个替补打分。"""
from __future__ import annotations

import jax
import jax.numpy as jnp
import numpy as np

from .env import MFEAT, OBS_PET, PFEAT, VDIM

H = 64


def _lin(key, i, o, g=1.0):
    return {"w": jax.nn.initializers.orthogonal(g)(key, (i, o)), "b": jnp.zeros(o)}


def _ap(p, x):
    return x @ p["w"] + p["b"]


def init(seed=0, h=H):
    k = iter(jax.random.split(jax.random.PRNGKey(seed), 40))
    s = 2 ** 0.5

    def tower():
        return dict(m=_lin(next(k), MFEAT, 32, s), p=_lin(next(k), 1 + PFEAT + 64, h, s), p2=_lin(next(k), h, h, s),
                    c=_lin(next(k), 6 * h + VDIM, 2 * h, s), c2=_lin(next(k), 2 * h, h, s))
    return dict(pi=tower(), vf=tower(), mv=_lin(next(k), h + 32 + 2 * h, 64, s), mvo=_lin(next(k), 64, 1, .01),
                sw=_lin(next(k), 3 * h, 64, s), swo=_lin(next(k), 64, 1, .01), v=_lin(next(k), h, 1, 1.0))


def _tower(t, pets, vol):
    b = pets.shape[0]
    mv = pets[:, :, 1 + PFEAT:].reshape(b, 12, 4, MFEAT)
    me = jax.nn.relu(_ap(t["m"], mv))
    x = jnp.concatenate([pets[:, :, :1 + PFEAT], me.mean(2), me.max(2)], -1)
    e = jax.nn.relu(_ap(t["p2"], jax.nn.relu(_ap(t["p"], x))))
    e = e * pets[:, :, :1]                       # 没见过的精灵清零
    act = pets[:, :, 4:5]                        # 场上那只
    own, opp = e[:, :6], e[:, 6:]
    ao, ap = (own * act[:, :6]).sum(1), (opp * act[:, 6:]).sum(1)
    alive = pets[:, :, 3:4]
    pool = [ao, ap, (own * alive[:, :6]).sum(1) / 6, own.max(1), (opp * alive[:, 6:]).sum(1) / 6, opp.max(1)]
    c = jax.nn.relu(_ap(t["c"], jnp.concatenate(pool + [vol], -1)))
    return jax.nn.relu(_ap(t["c2"], c)), me, own, ao, ap


def logits(p, pets, vol, mask):
    c, me, own, ao, ap = _tower(p["pi"], pets, vol)
    act = pets[:, :6, 4]
    ma = (me[:, :6] * act[:, :, None, None]).sum(1)              # 场上这只的 4 个技能
    ctx = jnp.concatenate([c, ao, ap], -1)[:, None]
    lm = _ap(p["mvo"], jax.nn.relu(_ap(p["mv"], jnp.concatenate([jnp.repeat(ctx, 4, 1), ma], -1))))[..., 0]
    c6 = jnp.repeat(jnp.concatenate([c, ap], -1)[:, None], 6, 1)
    ls = _ap(p["swo"], jax.nn.relu(_ap(p["sw"], jnp.concatenate([c6, own], -1))))[..., 0]
    z = jnp.concatenate([lm, ls, jnp.zeros((pets.shape[0], 1))], -1)
    return jnp.where(mask, z, -1e9)


def value(p, pets_full, vol):
    return jnp.tanh(_ap(p["v"], _tower(p["vf"], pets_full, vol)[0])[..., 0])


@jax.jit
def act(p, key, pets, vol, mask):
    lp = jax.nn.log_softmax(logits(p, pets, vol, mask))
    a = jax.random.categorical(key, lp)
    return a, jnp.take_along_axis(lp, a[:, None], 1)[:, 0]


@jax.jit
def best(p, pets, vol, mask):
    return logits(p, pets, vol, mask).argmax(-1)


value_jit = jax.jit(value)


def save(path, p):
    flat, _ = jax.tree_util.tree_flatten_with_path(p)
    np.savez_compressed(path, **{"/".join(str(k.key) for k in kp): np.asarray(v, np.float32) for kp, v in flat})


def load(path):
    out: dict = {}
    for k, v in np.load(path).items():
        d = out
        *hd, last = k.split("/")
        for x in hd:
            d = d.setdefault(x, {})
        want = {"m/w": MFEAT, "c/w": 6 * H + VDIM}.get("/".join(k.split("/")[-2:]))
        if want and v.shape[0] < want:           # 旧策略少几个新特征：补零，行为不变
            v = np.concatenate([v, np.zeros((want - v.shape[0], v.shape[1]), v.dtype)])
        d[last] = jnp.asarray(v)
    return out

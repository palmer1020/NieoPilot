"""阵容：按星数上限和「同类别只能带一只」组队，并写进模拟器状态。"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from . import engine as E

PETS = E.DATA["pets"]
COST = np.array([p["cost"] for p in PETS])
CLS = np.array([p["cls"] for p in PETS])
NAME = [p["name"] for p in PETS]
BY_NAME = {p["name"]: i for i, p in enumerate(PETS)}


_SETS = json.loads((Path(__file__).parent / "data" / "ladder_sets.json").read_text(encoding="utf-8"))
LADDER = np.array([n in _SETS["sets"] or n in _SETS["部分"] for n in NAME])   # 天梯录像里真有人用、配招可靠的精灵

REAL = np.array([[BY_NAME[n] for n in t] for t in _SETS["阵容"]])                    # 录像里的整套阵容


def pet_row(i: int, moves: list[int] | None = None) -> np.ndarray:
    p = PETS[i]
    r = np.zeros(E.PF, np.int32)
    r[E.HP] = r[E.MHP] = p["stats"][0]
    r[E.ATK:E.SPE + 1] = p["stats"][1:]
    r[E.PTYPE], r[E.PTRAIT], r[E.PIDX] = p["type"], E.TRAIT_IDX.get(p["trait"], 0), i
    for k, m in enumerate(moves or p["moves"]):
        r[E.MV0 + k] = E.MIDX[m]
        r[E.PP0 + k] = E.MOVES[E.MIDX[m], E.M_PP]
    return r


ROWS = np.stack([pet_row(i) for i in range(len(PETS))])


def legal(team, cap=35) -> bool:
    t = np.asarray(team)
    return COST[t].sum() <= cap and len(set(CLS[t])) == len(t)


def random_teams(rng, n: int, cap=35, size=6, weights=None) -> np.ndarray:
    """拒绝采样。weights: 每只被抽中的权重。"""
    out = np.zeros((n, size), np.int64)
    for i in range(n):
        while True:
            t = rng.choice(len(PETS), size, replace=False, p=weights)
            if legal(t, cap):
                out[i] = t
                break
    return out

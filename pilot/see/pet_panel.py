"""精灵背包右边信息栏上的数字：序号、等级、个体、六项能力值和学习力。用自己的数字小图，不靠 tesseract。

need 是「升级所需经验值」。
"""
import functools
import os
from typing import Dict, List, Optional

import numpy as np

from pilot.see.probes import TEMPLATES_DIR

STATS = {"atk": "攻击", "satk": "特攻", "sp": "速度", "def": "防御", "sdef": "特防", "hp": "体力"}
# 每一项第一个数字的左上角。字宽固定、左对齐，所以每个数字的位置都是死的
_ROW = {"atk": 329.3, "def": 329.3, "satk": 359.0, "sdef": 359.0, "sp": 389.0, "hp": 389.0}
_COL = {"atk": (697.0, 766.0), "satk": (697.0, 766.0), "sp": (697.0, 766.0),
        "def": (866.0, 934.7), "sdef": (866.0, 934.7), "hp": (866.0, 934.7)}
START = {"id": (803.0, 159.0), "lv": (803.0, 212.0), "dv": (889.0, 212.0), "need": (891.0, 239.2),
         **{s: (_COL[s][0], _ROW[s]) for s in STATS}, **{"ev_" + s: (_COL[s][1], _ROW[s]) for s in STATS}}
MOST = {"id": 4, "hp": 4, "need": 7}       # 最多几位，没写的是 3 位
PITCH = 8.95
CELL = (11, 15)
DIGITS = "pet_digits.npz"
FAR = 0.03              # 和哪个数字都差这么多，就当没认出来。实测对的都在 0.02 以内
SURE = 1.15             # 第二像的要比最像的差这么多倍，不然算认不准
SHIFTS = [(dx, dy) for dx in (-0.5, 0, 0.5) for dy in (-0.5, 0, 0.5)]


def _ink(a):
    """有多黄（标红的能力值也算），0 到 1。白色标签和蓝底都是 0。"""
    import cv2

    p = np.asarray(a).astype(np.float32)
    v = np.clip((p[..., 0] - np.maximum(p[..., 2], 30) - 20) / 190, 0, 1)
    return cv2.GaussianBlur(v, (0, 0), 0.6)


def _cell(ink, key: str, i: int, dx: float = 0, dy: float = 0):
    """第 i 个数字那一小块，位置精确到小数。"""
    import cv2

    x, y = START[key]
    return cv2.getRectSubPix(ink, CELL, (x + PITCH * i + dx + 4, y + dy + 6))


def _count(ink, key: str) -> int:
    n = 0
    while n < MOST.get(key, 3) and _cell(ink, key, n)[:, 3:8].sum() > 2:
        n += 1
    return n


@functools.lru_cache(maxsize=1)
def digits() -> Dict[str, np.ndarray]:
    with np.load(os.path.join(TEMPLATES_DIR, DIGITS)) as z:
        return {k: z[k].astype(np.float32) / 255 for k in z.files}


def teach(samples) -> Dict[str, np.ndarray]:
    """samples = [(截图, {项: "数字"})]，返回每个数字的小图，0 到 255。"""
    acc: Dict[str, List] = {}
    for a, truth in samples:
        ink = _ink(a)
        for key, text in truth.items():
            if _count(ink, key) != len(text):
                raise ValueError(f"{key} 应该是 {text}，看到 {_count(ink, key)} 个字")
            for i, ch in enumerate(text):
                acc.setdefault(ch, []).append(np.round(_cell(ink, key, i) * 255).astype(np.uint8))
    return {ch: np.unique(np.stack(v), axis=0) for ch, v in acc.items()}


def read_number(a, key: str, known=None) -> Optional[int]:
    """读一项。有一个字认不准就返回 None。"""
    known, ink, text = known or digits(), _ink(a), ""
    for i in range(_count(ink, key)):
        looks = [_cell(ink, key, i, *s) for s in SHIFTS]
        (d, ch), (second, _) = sorted((min(float(((lib - c) ** 2).mean((1, 2)).min()) for c in looks), n)
                                      for n, lib in known.items())[:2]
        if d > FAR or second < d * SURE:
            return None
        text += ch
    return int(text) if text else None


def read_panel(a) -> Dict[str, Optional[int]]:
    """整个信息栏。"""
    return {key: read_number(a, key) for key in START}


def read_ev(a) -> Optional[Dict[str, int]]:
    """六项学习力。有一项读不出或不合理就返回 None。"""
    ev = {s: read_number(a, "ev_" + s) for s in STATS}
    if None in ev.values() or max(ev.values()) > 255 or sum(ev.values()) > 510:
        return None
    return ev

"""取色和小模板比对。a 都是 700×1200 的 RGB 整数数组，a[y, x]。"""
import logging
import os
from typing import Optional, Tuple

import numpy as np

from pilot.base.config import DATA_DIR

log = logging.getLogger("pilot")
TEMPLATES_DIR = os.path.join(DATA_DIR, "templates")
_templates: dict = {}


def mean_rgb(a, box) -> np.ndarray:
    x0, y0, x1, y1 = box
    return a[y0:y1, x0:x1].reshape(-1, 3).mean(0)


def px(a, xy, r: int = 1) -> np.ndarray:
    """xy 周围 (2r+1) 见方的平均色。"""
    x, y = xy
    return mean_rgb(a, (x - r, y - r, x + r + 1, y + r + 1))


def near(c, ref, tol: float) -> bool:
    """三个通道的差加起来不超过 tol。"""
    return float(np.abs(np.asarray(c, float) - np.asarray(ref, float)).sum()) <= tol


def diff(a, b, box) -> float:
    """两张画面在 box 里的平均差。"""
    x0, y0, x1, y1 = box
    return float(np.abs(a[y0:y1, x0:x1] - b[y0:y1, x0:x1]).mean())


def btn(a, x, y) -> bool:
    """面板里的浅灰蓝按钮（约 150,175,200）；底色是深蓝 (0,100,203)。"""
    r, _g, b = a[y - 2:y + 3, x - 6:x + 7].mean((0, 1))
    return bool(r > 110 and b > 160)


def load_image(path: str) -> np.ndarray:
    from PIL import Image

    with Image.open(path) as im:
        return np.asarray(im.convert("RGB")).astype(int)


def tpl(name: str) -> Optional[np.ndarray]:
    """data/templates 里的小图。没有这张图返回 None，只提醒一次。"""
    if name not in _templates:
        path = os.path.join(TEMPLATES_DIR, name)
        _templates[name] = load_image(path) if os.path.isfile(path) else None
        if _templates[name] is None:
            log.warning("缺小图 %s，用到它的判断都当作没出现", name)
    return _templates[name]


def match(a, name: str, x: int, y: int, thr: float = 15.0) -> bool:
    """小图 name 的左上角放在 (x, y)，平均差小于 thr 算匹配。"""
    t = tpl(name)
    if t is None:
        return False
    h, w = t.shape[:2]
    return float(np.abs(a[y:y + h, x:x + w] - t).mean()) < thr


def find(a, template, box) -> Tuple[float, Tuple[int, int]]:
    """在 box 里找小图，返回 (像不像 -1~1, 中心坐标)。先去掉明暗差别再比。"""
    x0, y0, x1, y1 = box
    t = np.asarray(template, np.float32).mean(2)
    g = np.asarray(a[y0:y1, x0:x1], np.float32).mean(2)
    if g.shape[0] < t.shape[0] or g.shape[1] < t.shape[1]:
        return -1.0, (x0, y0)
    t = t - t.mean()
    windows = np.lib.stride_tricks.sliding_window_view(g, t.shape)
    dot = np.einsum("ijkl,kl->ij", windows, t)
    spread = np.sqrt(np.maximum(windows.var((2, 3)), 1e-6) * t.size * float((t * t).sum()) + 1e-6)
    score = dot / spread
    j, i = np.unravel_index(int(score.argmax()), score.shape)
    return float(score[j, i]), (x0 + int(i) + t.shape[1] // 2, y0 + int(j) + t.shape[0] // 2)

"""地图自己的数据：禁点、探针、点位、中立点。都写在 data/maps 里，流程只调用。"""
import functools
import json
import os
from typing import Dict, List, Tuple

from pilot.base.config import DATA_DIR
from pilot.see.probes import mean_rgb, near

MAPS_DIR = os.path.join(DATA_DIR, "maps")


@functools.lru_cache(maxsize=None)
def _load(name: str) -> dict:
    path = os.path.join(MAPS_DIR, name)
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_map_attr() -> Dict[int, dict]:
    """图号 → {"禁点": [...], "探针": {...}, "点": {...}}。"""
    return {int(m): v for m, v in _load("new_map.json").get("地图属性", {}).items() if m.isdigit()}


def load_stand_ok() -> Dict[int, List[Tuple[int, int]]]:
    """图号 → 站得住又不压刷新点的位置，第一个是本图中立点。"""
    return {int(m): [tuple(p) for p in v] for m, v in _load("spawn_points.json").get("_stand_ok", {}).items()}


def map_pt(name: str, mid: int) -> Tuple[int, int]:
    return tuple(load_map_attr()[mid]["点"][name])


def map_probe(name: str, mid: int, a) -> bool:
    """本图的小块探针：平均色和记下的颜色接近。"""
    p = load_map_attr()[mid]["探针"][name]
    return near(mean_rgb(a, p["box"]), p["rgb"], p.get("tol", 60))


def forbidden(mid, x: float, y: float) -> bool:
    """这个位置在本图的禁点框里（例如 22 图的水雷）。"""
    return any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in load_map_attr().get(mid, {}).get("禁点", ()))

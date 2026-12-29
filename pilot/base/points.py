"""具名点位。每组一个文件 data/points/<组>.json，键「组.名字」；有下一层时，"" 是它自己的位置。"""
import functools
import json
import os
from typing import Tuple

from pilot.base.config import DATA_DIR

POINTS_DIR = os.path.join(DATA_DIR, "points")


@functools.lru_cache(maxsize=None)
def _group(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def point(key: str) -> Tuple[int, int]:
    """「新地图.帕诺星系.海洋星」→ (345, 312)。没有就抛 KeyError。"""
    group, *names = key.split(".")
    path = os.path.join(POINTS_DIR, group + ".json")
    if not os.path.isfile(path):
        raise KeyError(f"没有点位文件 {group}.json（要找 {key}）")
    node = _group(path)
    for name in names:
        if not isinstance(node, dict) or name not in node:
            raise KeyError(f"{group}.json 里没有 {key}")
        node = node[name]
    if isinstance(node, dict):
        if "" not in node:
            raise KeyError(f"{key} 是一组点位，不是一个点")
        node = node[""]
    return tuple(node)

"""野外图的数据：刷新点、路线、备用图、点击优先级、要隐藏的编号。中立点和禁点在 pilot/see/maps.py。"""
import functools
import json
import os

from pilot.base import config

PATH = os.path.join(config.DATA_DIR, "maps", "wild_modes.json")


@functools.lru_cache(maxsize=None)
def _data() -> dict:
    with open(PATH, encoding="utf-8") as f:
        return json.load(f)


def _get(mid, key, default):
    return _data().get(str(mid), {}).get(key, default)


def map_ids() -> list:
    return [int(k) for k in _data() if not k.startswith("_")]


def timing() -> dict:
    """切图、逃跑、胜利之后多少秒刷新。"""
    return dict(_data()["_timing"])


def explore_maps() -> list:
    return list(_data()["_explore"])


def spawn_points(mid) -> dict:
    """{编号: {"click": (x, y), "scan": [框, ...]}}。没标过扫描框的 scan 是空表。"""
    return {int(n): {"click": tuple(p["click"]), "scan": [tuple(b) for b in p.get("scan", [])]}
            for n, p in _get(mid, "points", {}).items()}


def unchecked_points(mid) -> set:
    """坐标来自旧版客户端、新版还没核对的编号。"""
    return set(_get(mid, "old_points", []))


def wander(mid) -> bool:
    """精灵会走动的图：扫大框，不比基线。"""
    return _get(mid, "wander", False)


def route(mid) -> list:
    """从世界地图走到这张图的步骤。没有路线时是空表。

    每步是下面一种，"to" 是走完应到的图（没写就是不换图）：
    {"world": 区域名}、{"click": 点列表, "confirm": 弹框确认点}、{"interact": [从, 到]}、{"loop": 循环点列表}
    """
    return list(_get(mid, "route", []))


def exits(mid, to) -> list:
    """从 mid 直接去 to 要点的位置，多个是备选。没有直达就是空表。"""
    return [tuple(p) for p in _get(mid, "exits", {}).get(str(to), [])]


def switch_steps(mid, to) -> list:
    """从 mid 去 to 的步骤：有出口走出口，没有就走世界地图。"""
    points = _get(mid, "exits", {}).get(str(to))
    return [{"click": points, "to": to}] if points else route(to)


def backup(mid):
    return _get(mid, "backup", None)


def relay(mid) -> dict:
    """{刷新点编号: 打完要先走到的中继点}。"""
    return {int(n): tuple(p) for n, p in _get(mid, "relay", {}).items()}


def priority(mid) -> list:
    """资源/尼奥模式点哪些颜色，靠前的先点。"""
    return list(_get(mid, "priority", []))


def rare_colors(mid) -> list:
    """稀有模式点哪些颜色。"""
    return list(_get(mid, "rare", []))


def rare_only_points(mid) -> set:
    """边缘点：只在出稀有时才去。"""
    return set(_get(mid, "rare_only_points", []))


def rare_visit(mid):
    return _get(mid, "rare_visit", None)


def rare_window(mid):
    """稀有只在每小时的前几分钟刷；None 是不限。"""
    return _get(mid, "rare_window", None)


def hide_ids(mid) -> set:
    return set(_get(mid, "hide", []))

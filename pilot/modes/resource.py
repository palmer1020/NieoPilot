"""周六白天刷资源：每两小时换一张图，18 点结束。图的名单在 data/maps/resource_maps.json。"""
import datetime as dt
import json
import os
import time

from pilot.base import clock
from pilot.base.online_timer import under_12h
from pilot.modes import wild_maps as W
from pilot.modes.new_nieo_loop import run_home
from pilot.see.maps import MAPS_DIR

END_HOUR = 18


def resource_maps() -> list:
    """能跑的资源图。没有刷新点数据的跳过。"""
    with open(os.path.join(MAPS_DIR, "resource_maps.json"), encoding="utf-8") as f:
        return [x["map"] for x in json.load(f) if x.get("ok") and W.spawn_points(x["map"])]


def slot(now: dt.datetime, maps: list):
    """这两小时刷哪张图，刷到什么时候。"""
    end = now.replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=2 - now.hour % 2)
    return maps[(now.hour // 2) % len(maps)], min(end, now.replace(hour=END_HOUR, minute=0, second=0, microsecond=0))


def run_resource(lp, max_s: float = 0.0) -> dict:
    """刷到 18 点、软停、到时长，或在线满 12 小时（之后打了没有掉落）。哪张图出问题，今天就不再去。"""
    first = True
    maps, stop_at = resource_maps(), time.time() + max_s if max_s else None
    while maps:
        now = clock.beijing_now()
        if now.hour >= END_HOUR or not under_12h() or lp.soft_stopped():
            break
        home, end = slot(now, maps)
        left = (end - now).total_seconds()
        if stop_at:
            left = min(left, stop_at - time.time())
        if left <= 0:
            break
        lp.say(f"资源图 {home}，刷到 {end:%H:%M}")
        t = time.time()
        run_home(lp, home=home, max_s=left, prepare=first)
        first = False
        lp.until = 0.0
        if lp.out_of_capsules:
            break
        if time.time() - t < left - 60 and not lp.soft_stopped():
            lp.say(f"资源图 {home} 提前结束，今天不再去")
            maps.remove(home)
    lp.say(f"资源图结束 {dict(lp.stats)}")
    return dict(lp.stats)

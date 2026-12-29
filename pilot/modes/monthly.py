"""每月一次的附加项，按「尼尔日」所在的月份记在 logs/monthly/<号>_<年-月>.json。

bee      小蜜蜂奖励：第 28 天起，签到时领
capsule  发明室的超能胶囊：1 号起
renew    超能 NoNo 续费一个月：1 号起
没做成就第二天再试，到月底为止。
"""
import datetime as dt
import json
import os

from pilot.base.clock import beijing_now, nier_day
from pilot.base.config import ROOT
from pilot.base.stop import instance

DIR = os.path.join(ROOT, "logs", "monthly")
START_DAY = {"bee": 28, "capsule": 1, "renew": 1}


def read_json(path: str) -> dict:
    """读状态文件；没有就是空的。文件坏了先改名留底，再当作空的。"""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except ValueError:
        os.replace(path, path + ".bad")
        return {}


def write_json(path: str, data: dict) -> None:
    """先写临时文件再替换，中途被停掉也不会留下半个文件。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _path(d: dt.date) -> str:
    return os.path.join(DIR, f"{instance()}_{d:%Y-%m}.json")


def load(d=None) -> dict:
    """d 那天所在月份的记录，默认今天。"""
    return read_json(_path(d or nier_day()))


def mark(kind: str, val=True, d=None) -> None:
    """记下本月这一项做成了。"""
    d = d or nier_day()
    m = load(d)
    m[kind] = val
    m[f"{kind}_t"] = beijing_now().isoformat(timespec="seconds")
    write_json(_path(d), m)


note_ok = mark


def due(kind: str, d=None) -> bool:
    """已到起始日，而且本月还没做成。"""
    d = d or nier_day()
    return d.day >= START_DAY[kind] and not load(d).get(kind)


def note_fail(kind: str, why: str, d=None) -> None:
    """记一笔失败原因，这一项仍算没做。"""
    d = d or nier_day()
    m = load(d)
    m.setdefault(f"{kind}_fails", []).append(f"{d} {why}")
    write_json(_path(d), m)

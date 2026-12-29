"""本尼尔日在线多久。满 12 小时后，打普通精灵没有收益。"""
import datetime as dt
import glob
import logging
import os
import re
import time
from typing import Optional, Tuple

from pilot.base import accounts, clock
from pilot.base.config import load_local
from pilot.base.log_lines import login_uid
from pilot.base.stop import instance

log = logging.getLogger("pilot")
LIMIT_S = 12 * 3600
_STAMP = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?)\d*Z")
_logins: dict = {}
_memo = {"t": 0.0, "v": True, "inst": None}


def _stamp(line: str) -> Optional[dt.datetime]:
    m = _STAMP.search(line)
    return dt.datetime.fromisoformat(m.group(1)).replace(tzinfo=dt.timezone.utc) if m else None


def _login(path: str) -> Tuple[Optional[dt.datetime], Optional[str]]:
    """这份日志是谁、什么时候登录的。"""
    if path not in _logins:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                uid = login_uid(line)
                if uid and _stamp(line):
                    _logins[path] = (_stamp(line), uid)
                    break
    return _logins.get(path, (None, None))


def _last(path: str) -> Optional[dt.datetime]:
    with open(path, "rb") as f:
        f.seek(max(0, os.path.getsize(path) - 8192))
        lines = f.read().decode("utf-8", "ignore").splitlines()
    return next((s for s in map(_stamp, reversed(lines)) if s), None)


def online_seconds(uid: str, now: Optional[dt.datetime] = None) -> float:
    now = now or clock.beijing_now()
    day0, total = clock.last_six_am(now), 0.0
    for path in glob.glob(os.path.join(accounts.GAME_LOG_DIR, "log-*.log")):
        if os.path.getmtime(path) < day0.timestamp():
            continue
        login, who = _login(path)
        last = _last(path)
        if who == uid and last:
            total += max(0.0, (min(last, now) - max(login, day0)).total_seconds())
    return total


def nier_day_first_half(now: Optional[dt.datetime] = None) -> bool:
    return 6 <= (now or clock.beijing_now()).hour < 18


def under_12h() -> bool:
    """在线不满 12 小时。local.json 没写本号的米米号，或日志读不了，就按北京 6 到 18 点算。60 秒内复用上次结果。"""
    me = instance()
    if _memo["inst"] == me and time.time() - _memo["t"] < 60:
        return _memo["v"]
    uid = load_local().get("uids", {}).get(me)
    try:
        v = online_seconds(str(uid)) < LIMIT_S if uid else nier_day_first_half()
    except OSError as e:
        log.warning("读不了在线时长：%s", e)
        v = nier_day_first_half()
    _memo.update(t=time.time(), v=v, inst=me)
    return v

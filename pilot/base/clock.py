"""时间。尼尔日 = 北京 06:00 到次日 06:00。"""
import datetime as dt
from typing import Optional

BEIJING = dt.timezone(dt.timedelta(hours=8))


def beijing_now() -> dt.datetime:
    return dt.datetime.now(BEIJING)


def nier_day(now: Optional[dt.datetime] = None) -> dt.date:
    """现在属于哪个尼尔日。"""
    now = (now or beijing_now()).astimezone(BEIJING)
    return (now - dt.timedelta(hours=6)).date()


def last_six_am(now: Optional[dt.datetime] = None) -> dt.datetime:
    """最近一个已经过去的北京 06:00。"""
    day = nier_day(now)
    return dt.datetime(day.year, day.month, day.day, 6, tzinfo=BEIJING)

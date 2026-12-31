"""停止。所有模式只用这里的函数判断要不要停。"""
import os
from typing import Optional

from pilot.base.config import ROOT


def instance() -> str:
    """当前是哪个号：main 大号，alt 小号，alt3 小小号。"""
    return (os.environ.get("NIEO_INSTANCE") or "main").strip().lower()


def stop_file(inst: Optional[str] = None) -> str:
    """立刻停：大号 STOP_NIEO，其它号 STOP_NIEO_<号>。"""
    inst = inst or instance()
    return os.path.join(ROOT, "STOP_NIEO" if inst == "main" else f"STOP_NIEO_{inst}")


def stop_requested() -> bool:
    return os.path.exists(stop_file())


def soft_stop_file(inst: Optional[str] = None) -> str:
    """软停：打完这一场再停。"""
    return os.path.join(ROOT, f"SOFT_STOP_{inst or instance()}")


def soft_stop_requested() -> bool:
    return os.path.exists(soft_stop_file())


class Stopped(BaseException):
    """有停止文件时抛出。用 BaseException，中间的 except Exception 不会把它吞掉。"""


def check_stop(where: str = "") -> None:
    """循环里每回合调一次。"""
    if stop_requested():
        raise Stopped(where)

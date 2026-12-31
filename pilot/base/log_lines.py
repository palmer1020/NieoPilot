"""游戏日志一行里能认出什么。只认新客户端的格式。"""
import re
from typing import Optional

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_MAP = re.compile(r"avm_trace: \[URL\] resource/map/(\d+)\.swf")
_LOGIN = re.compile(r"login[\\/]Login\.swf")
_SOUND = re.compile(r"resource[\\/]pet[\\/]sound[\\/](\d+)\.mp3")
_TIMED_OUT = re.compile(r"Connection to .+ timed out", re.I)
_UID = re.compile(r"logged in as (\d+)")


def _number(pattern, line: str) -> Optional[int]:
    m = pattern.search(line)
    return int(m.group(1)) if m else None


def clean(raw: bytes) -> str:
    """去掉颜色控制符和首尾空白。"""
    return _ANSI.sub("", raw.decode("utf-8", errors="ignore")).strip()


def first_map_id_in_line(line: str) -> Optional[int]:
    """这一行在加载哪张地图。"""
    return _number(_MAP, line)


def sound_id(line: str) -> Optional[int]:
    """稀有精灵刷出时会找它的声音文件，返回精灵编号。"""
    return _number(_SOUND, line)


def login_uid(line: str) -> Optional[str]:
    m = _UID.search(line)
    return m.group(1) if m else None


def line_has_login_swf(line: str) -> bool:
    """回到了登录页。"""
    return bool(_LOGIN.search(line))


def connection_timed_out(line: str) -> bool:
    """连不上游戏服务器。"""
    return bool(_TIMED_OUT.search(line))

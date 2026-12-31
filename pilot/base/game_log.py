"""游戏日志。一个后台线程跟读，谁要看就开一个 Reader，互不影响。

游戏每次启动新建一个日志文件，重启后自动换到新文件。
"""
import logging
import os
import threading
import time
from collections import deque
from typing import List, Optional

from pilot.base import accounts, log_lines

log = logging.getLogger("pilot")


class GameLog:
    def __init__(self, find_path=accounts.instance_log, poll_s: float = 0.05):
        self._find_path = find_path
        self._poll_s = poll_s
        self._rows: deque = deque(maxlen=8000)      # (序号, 时间, 内容)
        self._seq = 0
        self._changed = threading.Condition()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._looked = threading.Event()            # 第一次找过日志了
        self._file = None
        self._rest = b""
        self._first = True
        self._left_off = ("", 0)                    # 出错重开同一个文件时从这里接着读
        self.path = ""
        self.last_map: Optional[int] = None         # 最近一次加载的地图；在登录页时是 None
        self.at_login = False                       # 日志里最后出现的是登录页
        self._opened_at = 0.0
        self._line_at = 0.0

    def start(self) -> None:
        """开始跟读。等旧内容看完才返回，这样一接上就知道现在在哪张图。"""
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._looked.clear()
        self._thread = threading.Thread(target=self._run, name="GameLog", daemon=True)
        self._thread.start()
        self._looked.wait(3)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(2)
        self._close()

    def reader(self) -> "Reader":
        """从现在开始读。要先开 Reader 再点击，才不会漏掉点击后的日志。"""
        return Reader(self)

    def wait_new_file(self, after: float, timeout_s: float) -> bool:
        """等到 after 之后换上新日志并且读到了内容。"""
        with self._changed:
            return self._changed.wait_for(lambda: self._opened_at >= after and self._line_at >= after, timeout_s)

    def _run(self) -> None:
        next_check = 0.0
        while not self._stop.is_set():
            try:
                if time.time() >= next_check:
                    self._follow()
                    self._looked.set()
                    next_check = time.time() + 0.5
                if not self._read():
                    self._stop.wait(self._poll_s)
            except Exception:
                log.exception("跟读游戏日志出错，1 秒后重来")
                self._close()
                self._stop.wait(1.0)

    def _follow(self) -> None:
        """换到本号最新的日志。一时找不到就继续读手上这个。"""
        path = self._find_path()
        if path and path != self.path:
            self._close()
            self._file = open(path, "rb")
            if self._first:
                self._skip_history()
            elif path == self._left_off[0]:
                self._file.seek(self._left_off[1])
            self.path = path
            self._opened_at = time.time()
            log.info("跟读游戏日志 %s", os.path.basename(path))
        self._first = False

    def _skip_history(self) -> None:
        """程序刚打开：旧内容不重放，只记下现在在哪张图。"""
        for raw in self._file.read().split(b"\n"):
            self._note_map(log_lines.clean(raw))

    def _note_map(self, line: str) -> None:
        m = log_lines.first_map_id_in_line(line)
        if m is not None:
            self.last_map, self.at_login = m, False
        elif log_lines.line_has_login_swf(line):
            self.last_map, self.at_login = None, True

    def _read(self) -> bool:
        chunk = self._file.read() if self._file else b""
        if not chunk:
            return False
        *lines, self._rest = (self._rest + chunk).split(b"\n")
        for raw in lines:
            line = log_lines.clean(raw)
            if line:
                self.feed(line)
        return True

    def feed(self, line: str) -> None:
        with self._changed:
            self._note_map(line)
            self._seq += 1
            self._line_at = time.time()
            self._rows.append((self._seq, self._line_at, line))
            self._changed.notify_all()

    def _close(self) -> None:
        if self._file:
            self._left_off = (self.path, self._file.tell() - len(self._rest))
            self._file.close()
        self._file, self._rest, self.path = None, b"", ""


class Reader:
    """自己记着读到哪了。"""

    def __init__(self, source: GameLog):
        self._log = source
        with source._changed:
            self._seq = source._seq
        self.time = 0.0         # poll_map / wait 最近认到的那一行是什么时候出现的

    def _take(self) -> List[tuple]:
        rows = [r for r in self._log._rows if r[0] > self._seq]
        if rows:
            self._seq = rows[-1][0]
        return rows

    def lines(self) -> List[str]:
        """上次读完之后的新内容。"""
        with self._log._changed:
            return [r[2] for r in self._take()]

    def poll_map(self) -> Optional[int]:
        """上次读完之后最后加载的地图，没有就是 None。战斗结束也靠它：回到地图会重新加载。"""
        got = None
        with self._log._changed:
            for _seq, at, line in self._take():
                m = log_lines.first_map_id_in_line(line)
                if m is not None:
                    got, self.time = m, at
        return got

    def wait(self, match, timeout_s: float) -> Optional[str]:
        """等到有一行满足 match(line)，返回那一行；后面的留着下次读。超时返回 None。"""
        end = time.time() + timeout_s
        with self._log._changed:
            while True:
                for seq, at, line in [r for r in self._log._rows if r[0] > self._seq]:
                    self._seq = seq
                    if match(line):
                        self.time = at
                        return line
                left = end - time.time()
                if left <= 0:
                    return None
                self._log._changed.wait(left)

    def wait_map(self, map_id: Optional[int] = None, timeout_s: float = 15.0) -> Optional[int]:
        """等加载指定地图，不写就是任意一张。返回地图号，超时返回 None。"""
        line = self.wait(lambda s: log_lines.first_map_id_in_line(s) is not None and map_id in (None, log_lines.first_map_id_in_line(s)),
                         timeout_s)
        return log_lines.first_map_id_in_line(line) if line else None

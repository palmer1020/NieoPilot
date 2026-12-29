"""游戏窗口和画布。所有坐标都是 1200×700 画布坐标，这里负责换算成窗口里的像素。

画布按「占窗口客户区的比例」保存，窗口挪动、缩放、重启后都不用重新量。
"""
import math
from typing import Optional, Tuple

import numpy as np

from pilot.base import accounts
from pilot.base.config import GAME_LOGIC_H, GAME_LOGIC_W

Box = Tuple[float, float, float, float]     # (x, y, 宽, 高)


def letterbox(w: float, h: float) -> Box:
    """在 w×h 里等比居中放一块 12:7 的画布。"""
    scale = min(w / GAME_LOGIC_W, h / GAME_LOGIC_H)
    cw, ch = GAME_LOGIC_W * scale, GAME_LOGIC_H * scale
    return (w - cw) / 2, (h - ch) / 2, cw, ch


def _first_lit(ratio) -> Optional[int]:
    hit = np.flatnonzero(ratio >= 0.5)
    return int(hit[0]) if len(hit) else None


def find_canvas(client: np.ndarray) -> Optional[Box]:
    """从整个客户区的截图量画布：四边各自往里找第一条过半不是纯黑的线，去掉黑边再放 12:7。

    只能在登录页量。太空站这类地图本身有大片纯黑，会量小。量不准时返回 None。
    """
    h, w = client.shape[:2]
    lit = client[..., :3].any(axis=2)
    cols, rows = lit.mean(axis=0), lit.mean(axis=1)
    pads = [_first_lit(cols), _first_lit(rows), _first_lit(cols[::-1]), _first_lit(rows[::-1])]
    if None in pads:
        return None
    left, top, right, bottom = pads
    if left + right >= w * 0.25 or top + bottom >= h * 0.25:
        return None
    x, y, cw, ch = letterbox(w - left - right, h - top - bottom)
    x, y = x + left, y + top
    if cw < 600 or ch < 350:
        return None

    x0, y0 = int(x), int(y)
    canvas = client[y0:math.ceil(y + ch), x0:math.ceil(x + cw), :3].mean(axis=2) > 8
    if min(canvas.mean(), canvas[:, :3].mean(), canvas[:, -3:].mean()) < 0.5:
        return None
    return x, y, cw, ch


class GameWindow:
    def __init__(self):
        self.hwnd = 0
        self._canvas: Optional[Box] = None      # 量好的画布，占客户区的比例

    def find_window(self) -> bool:
        """找本号的游戏窗口。"""
        self.hwnd = accounts.bound_hwnd()
        return self.hwnd != 0

    def client_size(self) -> Tuple[int, int]:
        import win32gui

        left, top, right, bottom = win32gui.GetClientRect(self.hwnd)
        return right - left, bottom - top

    def measure(self, client: np.ndarray) -> bool:
        """在登录页量一次画布。量不准就沿用原来的，返回 False。"""
        box = find_canvas(client)
        if box is None:
            return False
        h, w = client.shape[:2]
        self._canvas = (box[0] / w, box[1] / h, box[2] / w, box[3] / h)
        return True

    def get_current_viewport(self) -> Box:
        """画布在客户区里的位置。没量过就按窗口大小居中算。"""
        w, h = self.client_size()
        if self._canvas is None:
            return letterbox(w, h)
        x, y, cw, ch = self._canvas
        return x * w, y * h, cw * w, ch * h

    def to_client(self, gx: float, gy: float) -> Tuple[int, int]:
        """画布坐标 → 客户区像素。后台点击用。"""
        x, y, w, h = self.get_current_viewport()
        return int(x + gx / GAME_LOGIC_W * w), int(y + gy / GAME_LOGIC_H * h)

    def game_to_screen(self, gx: float, gy: float) -> Tuple[int, int]:
        """画布坐标 → 屏幕像素。只有真鼠标才用。"""
        import win32gui

        return win32gui.ClientToScreen(self.hwnd, self.to_client(gx, gy))

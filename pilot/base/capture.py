"""截图。向游戏窗口直接要画面，窗口被挡住也能截；最小化了就先放回来再截。"""
import threading

import numpy as np

from pilot.base import screens
from pilot.base.config import GAME_LOGIC_H, GAME_LOGIC_W
from pilot.base.window import GameWindow

PW_CLIENTONLY_FULLCONTENT = 3


class CaptureError(RuntimeError):
    """截不到游戏画面。"""


def to_canvas(client: np.ndarray, box) -> np.ndarray:
    """从客户区截图取出画布，缩放成 700×1200×3（最近邻）。"""
    h, w = client.shape[:2]
    x, y, cw, ch = box
    xs = (x + (np.arange(GAME_LOGIC_W) + 0.5) * cw / GAME_LOGIC_W).astype(int).clip(0, w - 1)
    ys = (y + (np.arange(GAME_LOGIC_H) + 0.5) * ch / GAME_LOGIC_H).astype(int).clip(0, h - 1)
    return client[ys][:, xs].astype(np.int32)


class FastGrab:
    """反复截图时复用同一块位图，比每次新建快。"""

    def __init__(self, window: GameWindow):
        self.window = window
        self._key = None
        self._lock = threading.RLock()      # 弹框守护和主流程会同时截图

    def grab(self) -> np.ndarray:
        """当前画面：a[y, x] 就是画布坐标 (x, y) 的 RGB。"""
        client = self.client()
        return to_canvas(client, self.window.get_current_viewport())

    def client(self) -> np.ndarray:
        """整个客户区，RGB，原始大小。"""
        import ctypes

        with self._lock:
            self._prepare()
            for _ in range(2):
                if ctypes.windll.user32.PrintWindow(self._hwnd, self._mem.GetSafeHdc(), PW_CLIENTONLY_FULLCONTENT):
                    raw = np.frombuffer(self._bmp.GetBitmapBits(True), np.uint8)
                    return raw.reshape(self._h, self._w, 4)[..., 2::-1]
        raise CaptureError("游戏窗口没有给出画面")

    def _prepare(self) -> None:
        import win32gui
        import win32ui

        hwnd = self.window.hwnd
        if not hwnd or not win32gui.IsWindow(hwnd):
            raise CaptureError("游戏窗口不在了")
        screens.bring_back(hwnd)
        w, h = self.window.client_size()
        if w <= 0 or h <= 0:
            raise CaptureError("游戏窗口被最小化了")
        if (hwnd, w, h) == self._key:
            return
        self.close()
        self._hwnd, self._w, self._h = hwnd, w, h
        self._hdc = win32gui.GetWindowDC(hwnd)
        self._dc = win32ui.CreateDCFromHandle(self._hdc)
        self._mem = self._dc.CreateCompatibleDC()
        self._bmp = win32ui.CreateBitmap()
        self._bmp.CreateCompatibleBitmap(self._dc, w, h)
        self._mem.SelectObject(self._bmp)
        self._key = (hwnd, w, h)

    def close(self) -> None:
        import win32gui

        with self._lock:
            if self._key is None:
                return
            self._key = None
            try:
                win32gui.DeleteObject(self._bmp.GetHandle())
                self._mem.DeleteDC()
                self._dc.DeleteDC()
                win32gui.ReleaseDC(self._hwnd, self._hdc)
            except Exception:
                pass    # 窗口已经关掉时，它的 DC 也跟着没了

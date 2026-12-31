"""点击。默认都是后台消息，不动真鼠标；只有 click_overlay 会借用一下真鼠标。"""
import time

from pilot.base.window import GameWindow


def lparam(x: int, y: int) -> int:
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


class Mouse:
    def __init__(self, window: GameWindow):
        self.window = window

    def _post(self, message: int, buttons: int, gx: float, gy: float) -> None:
        import win32gui

        win32gui.PostMessage(self.window.hwnd, message, buttons, lparam(*self.window.to_client(gx, gy)))

    def hover_background(self, gx: float, gy: float) -> None:
        """把后台鼠标挪到这里，会弹出悬停提示。"""
        import win32con

        self._post(win32con.WM_MOUSEMOVE, 0, gx, gy)

    def _down(self, gx: float, gy: float) -> None:
        # 新客户端点在「最后一次鼠标移动」的位置，不看按键消息自带的坐标，所以每次都先移动
        import win32con

        self.hover_background(gx, gy)
        self._post(win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, gx, gy)

    def _up(self, gx: float, gy: float) -> None:
        import win32con

        self._post(win32con.WM_MOUSEMOVE, win32con.MK_LBUTTON, gx, gy)
        self._post(win32con.WM_LBUTTONUP, 0, gx, gy)

    def click_background(self, gx: float, gy: float) -> None:
        self._down(gx, gy)
        time.sleep(0.03)
        self._up(gx, gy)

    def drag_background(self, x0: float, y0: float, x1: float, y1: float, steps: int = 25, step_s: float = 0.03) -> None:
        """按住拖过去再松开。"""
        import win32con

        self.hover_background(x0, y0)
        time.sleep(0.05)
        self._down(x0, y0)
        time.sleep(0.12)
        for i in range(1, steps + 1):
            t = i / steps
            self._post(win32con.WM_MOUSEMOVE, win32con.MK_LBUTTON, x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
            time.sleep(step_s)
        time.sleep(0.12)
        self._up(x1, y1)

    def click_overlay(self, gx: float, gy: float) -> bool:
        """点「设置、退出账号」这一层。它不收后台消息，只认前台窗口上的真鼠标。

        约占用真鼠标 0.4 秒，点完把鼠标和前台窗口还回去。窗口切不到前台就不点，返回 False。
        """
        import win32api
        import win32con
        import win32gui

        hwnd = self.window.hwnd
        old_pos, old_front = win32api.GetCursorPos(), win32gui.GetForegroundWindow()
        try:
            if old_front != hwnd:
                self._to_front(hwnd)
                time.sleep(0.25)
            if win32gui.GetForegroundWindow() != hwnd:
                return False
            win32api.SetCursorPos(self.window.game_to_screen(gx, gy))
            time.sleep(0.08)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
            time.sleep(0.06)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            time.sleep(0.08)
            return True
        finally:
            win32api.SetCursorPos(old_pos)
            if old_front and old_front != hwnd:
                self._to_front(old_front)

    @staticmethod
    def _to_front(hwnd: int) -> None:
        import win32api
        import win32con
        import win32gui

        for press_alt in (False, True):     # 系统不让抢前台时，先按一下 Alt 就可以
            if press_alt:
                win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
                win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
            try:
                win32gui.SetForegroundWindow(hwnd)
                return
            except win32gui.error:
                pass

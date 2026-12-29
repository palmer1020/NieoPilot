"""假的 Windows 接口：不开游戏、不在 Windows 上也能测。"""
import sys
import types


class Win32:
    def __init__(self):
        self.client = (1200, 700)
        self.origin = (0, 0)
        self.front = 1
        self.cursor = (5, 5)
        self.posted = []        # (消息, 按键, x, y)
        self.real_clicks = []
        self.front_works = True

    def post(self, _hwnd, message, buttons, lp):
        self.posted.append((message, buttons, lp & 0xFFFF, lp >> 16))

    def set_front(self, hwnd):
        if self.front_works:
            self.front = hwnd

    def set_cursor(self, pos):
        self.cursor = pos

    def mouse_event(self, *_args):
        self.real_clicks.append((self.front, self.cursor))


def install(monkeypatch) -> Win32:
    fake = Win32()
    con = dict(WM_MOUSEMOVE=0x200, WM_LBUTTONDOWN=0x201, WM_LBUTTONUP=0x202, MK_LBUTTON=1,
               MOUSEEVENTF_LEFTDOWN=2, MOUSEEVENTF_LEFTUP=4, VK_MENU=18, KEYEVENTF_KEYUP=2)
    gui = dict(GetClientRect=lambda h: (0, 0, *fake.client), PostMessage=fake.post,
               ClientToScreen=lambda h, p: (fake.origin[0] + p[0], fake.origin[1] + p[1]),
               GetForegroundWindow=lambda: fake.front, SetForegroundWindow=fake.set_front, error=OSError)
    api = dict(GetCursorPos=lambda: fake.cursor, SetCursorPos=fake.set_cursor, mouse_event=fake.mouse_event,
               keybd_event=lambda *a: None)
    for name, members in (("win32con", con), ("win32gui", gui), ("win32api", api)):
        monkeypatch.setitem(sys.modules, name, types.SimpleNamespace(**members))
    return fake

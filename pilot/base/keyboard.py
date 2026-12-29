"""往游戏里打字。全是后台消息，不占真键盘。先点好输入框再用。"""
import contextlib
import time

from pilot.base.window import GameWindow

SHIFT, CTRL = (0x10, 0xA0), (0x11, 0xA2)


class Keyboard:
    def __init__(self, window: GameWindow):
        self.window = window

    def _key(self, vk: int, ch: str = "") -> None:
        """按一个键。按下、字符、抬起三条消息都要发，只发字符没反应；间隔太短会多打出字。"""
        import win32api
        import win32con
        import win32gui

        scan = 1 | (win32api.MapVirtualKey(vk, 0) << 16)
        win32gui.PostMessage(self.window.hwnd, win32con.WM_KEYDOWN, vk, scan)
        time.sleep(0.05)
        if ch:
            win32gui.PostMessage(self.window.hwnd, win32con.WM_CHAR, ord(ch), scan)
            time.sleep(0.05)
        win32gui.PostMessage(self.window.hwnd, win32con.WM_KEYUP, vk, scan | (3 << 30))
        time.sleep(0.1)

    @contextlib.contextmanager
    def _attached(self):
        """后台消息里的 Shift、Ctrl 不算数，要挂到游戏线程上直接改它的按键状态。给出 hold(键, 按没按)。"""
        import ctypes

        import win32api
        import win32process

        user32 = ctypes.windll.user32
        theirs = win32process.GetWindowThreadProcessId(self.window.hwnd)[0]
        mine = win32api.GetCurrentThreadId()

        def hold(keys, down: bool) -> None:
            state = (ctypes.c_ubyte * 256)()
            user32.GetKeyboardState(state)
            for k in keys:
                state[k] = 0x80 if down else 0
            user32.SetKeyboardState(state)

        user32.AttachThreadInput(mine, theirs, True)
        try:
            yield hold
        finally:
            hold(SHIFT + CTRL, False)
            user32.AttachThreadInput(mine, theirs, False)

    def _clear(self, n: int) -> None:
        import win32con

        if n:
            self._key(win32con.VK_END)      # 光标落在点击处，不先到末尾就删不干净
        for _ in range(n):
            self._key(win32con.VK_BACK)

    def type_text(self, text: str, clear: int = 0) -> None:
        """一个个打字，大写也行。clear 是先退格几次。"""
        import win32api

        self._clear(clear)
        with self._attached() as hold:
            for ch in text:
                vk = win32api.VkKeyScan(ch)
                if vk == -1:
                    raise ValueError(f"打不出这个字符：{ch!r}")
                shift = bool((vk >> 8) & 1)
                if shift:
                    hold(SHIFT, True)
                self._key(vk & 0xFF, ch)
                if shift:
                    hold(SHIFT, False)

    def paste_text(self, text: str, clear: int = 0) -> None:
        """放进剪贴板再粘贴。粘上没有由调用方看画面。"""
        import win32clipboard
        import win32con

        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(text, win32con.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        self._clear(clear)
        with self._attached() as hold:
            hold(CTRL, True)
            self._key(ord("V"))

    def type_digits(self, digits: str, clear: int = 0) -> None:
        """数字框只认按键，不发字符消息。"""
        self._clear(clear)
        for ch in digits:
            self._key(ord(ch))

"""全局热键 Shift+Esc：不管当前在用哪个窗口，按下就停。"""
import ctypes
import logging

MOD_SHIFT, MOD_NOREPEAT, VK_ESCAPE, WM_HOTKEY = 0x0004, 0x4000, 0x1B, 0x0312
log = logging.getLogger("pilot")


def on_shift_esc(do) -> bool:
    """按一次做一次 do()，一直等着。登记和收消息要在同一个线程里。登记不上返回 False。"""
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    if not user32.RegisterHotKey(None, 1, MOD_SHIFT | MOD_NOREPEAT, VK_ESCAPE):
        log.info("Shift+Esc 登记不上，已经有别的程序在用")
        return False
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == WM_HOTKEY:
            do()
    return True

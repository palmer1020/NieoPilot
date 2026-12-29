"""一个号的游戏：窗口、截图、鼠标、日志放在一起，加上启动、关闭、重启。"""
import logging
import os
import subprocess
import time

from pilot.base import accounts, config, screens
from pilot.base.capture import FastGrab, CaptureError
from pilot.base.game_log import GameLog
from pilot.base.mouse import Mouse
from pilot.base.stop import check_stop
from pilot.base.window import GameWindow

log = logging.getLogger("pilot")

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
SYNCHRONIZE = 0x00100000


def use_real_pixels() -> None:
    """让系统报真实像素。不设的话，屏幕缩放不是 100% 时截图和点击都会偏。

    要按每块屏各算各的（-4）。-2 只认主屏的缩放：主屏 125%、游戏屏 100% 时，窗口会被多报 1.25 倍，截图右边和下面多出黑边。
    """
    import ctypes

    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))


class Game:
    def __init__(self):
        self.window = GameWindow()
        self.capture = FastGrab(self.window)
        self.mouse = Mouse(self.window)
        self.log = GameLog()

    def connect(self) -> bool:
        """接上已经开着的游戏，没开返回 False。"""
        use_real_pixels()
        self.log.start()
        return self.window.find_window()

    def launch_game(self, timeout_s: float = 20.0) -> bool:
        """游戏没开就启动它，放到本号的屏上。"""
        if self.connect():
            return True
        exe = config.game_path()
        with accounts.launch_lock():
            accounts.pin_pid(self._spawn(exe))
            end = time.time() + timeout_s
            while time.time() < end:
                check_stop("启动游戏")
                if self.window.find_window():
                    screens.maximize_game_on_right(self.window.hwnd)
                    return True
                time.sleep(0.5)
        log.error("游戏启动了，但 %.0f 秒内没看到窗口", timeout_s)
        return False

    @staticmethod
    def _spawn(exe: str) -> int:
        """和本程序脱钩启动，本程序退出时游戏不会跟着关。返回进程号。"""
        flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        for extra in (CREATE_BREAKAWAY_FROM_JOB, 0):
            try:
                return subprocess.Popen(exe, cwd=os.path.dirname(exe), stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, creationflags=flags | extra).pid
            except OSError:
                if not extra:
                    raise
        raise AssertionError

    def close_game(self, timeout_s: float = 10.0) -> bool:
        """关掉本号的游戏。先正常关，超时再结束这一个进程。"""
        if not self.window.find_window():
            return True
        import win32con
        import win32gui
        import win32process

        hwnd = self.window.hwnd
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        self.capture.close()
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        end = time.time() + timeout_s
        while win32gui.IsWindow(hwnd) and time.time() < end:
            time.sleep(0.2)
        if win32gui.IsWindow(hwnd):
            log.warning("游戏 %.0f 秒内没关掉，结束进程 %s", timeout_s, pid)
            self._kill(pid)
        self.window.hwnd = 0
        return not win32gui.IsWindow(hwnd)

    @staticmethod
    def _kill(pid: int) -> None:
        import win32api
        import win32con
        import win32event

        h = win32api.OpenProcess(win32con.PROCESS_TERMINATE | SYNCHRONIZE, False, pid)
        try:
            win32api.TerminateProcess(h, 0)
            win32event.WaitForSingleObject(h, 5000)
        finally:
            h.Close()

    def restart_game(self, ready_timeout_s: float = 60.0) -> bool:
        """关掉重开，等到日志接上、画面出来。"""
        if not self.close_game():
            log.error("关不掉旧游戏")
            return False
        time.sleep(1.0)
        started = time.time()
        if not self.launch_game():
            return False
        if not self.log.wait_new_file(started - 1.0, 20.0):
            log.warning("20 秒内没读到新日志")
        end = time.time() + ready_timeout_s
        while time.time() < end:
            check_stop("等游戏画面")
            if self._has_picture():
                return True
            time.sleep(1.0)
        log.error("游戏开了，但 %.0f 秒内没有画面", ready_timeout_s)
        return False

    def _has_picture(self) -> bool:
        try:
            return (self.capture.client().max(axis=2) > 10).mean() > 0.5
        except CaptureError:
            return False

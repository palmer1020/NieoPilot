"""关弹框。"""
import threading
import time

from pilot.act import screen
from pilot.act.screen import click, say, wait
from pilot.base.stop import Stopped
from pilot.see.dialogs import (INVITE_CANCEL, ONE_OK, TALL_OK, TWO2_CANCEL, TWO2_OK, TWO_CANCEL, TWO_OK, classify, dialog_kind, dlg)
from pilot.see.probes import diff

BODY = (400, 300, 800, 420)     # 框里放内容的地方


def _press(xy, a, gone) -> None:
    """点一下，等这一层消失或者换成下一个框；0.5 秒没反应就补点一次。"""
    for _ in range(2):
        click(*xy, ui=True)
        if wait(lambda b: gone(b) or diff(b, a, BODY) > 8, 0.5, 0.05) is not None:
            return


def handle_dialogs(two: str = "cancel", quiet: float = 0.8, first_to: float = 0.0, limit: int = 30) -> list:
    """看到框就处理，直到 quiet 秒没有新框。two='confirm' 点左边确认，'cancel' 点右边取消；玩家邀请一律取消。返回 [(种类, 动作), ...]。"""
    confirm = two == "confirm"
    where = {"two": TWO_OK if confirm else TWO_CANCEL, "two2": TWO2_OK if confirm else TWO2_CANCEL,
             "tall": TALL_OK, "one": ONE_OK, "invite": INVITE_CANCEL}
    done = []
    to = max(first_to, quiet)
    while len(done) < limit:
        a = wait(lambda b: dialog_kind(b) is not None, to)
        if a is None:
            break
        kind = dialog_kind(a)
        _press(where[kind], a, lambda b: dialog_kind(b) is None)
        done.append((kind, two if kind in ("two", "two2") else "cancel" if kind == "invite" else "ok"))
        to = quiet
    if done:
        say(f"对话框处理：{done}")
    return done


def clear_dialogs(quiet: float = 3.0, first_to: float = 0.0, at=ONE_OK, limit: int = 20) -> int:
    """把一个接一个的单按钮框点掉，直到 quiet 秒没有新的。返回点了几个。"""
    n, to = 0, max(first_to, quiet)
    while n < limit:
        a = wait(dlg, to)
        if a is None:
            break
        _press(at, a, lambda b: not dlg(b))
        n += 1
        to = quiet
    return n


class GlobalDialogGuard:
    """后台一直看着，出现单按钮框、胜利结算、人物面板、玩家邀请就关掉。扭蛋时要 pause。两按钮框不碰。"""

    def __init__(self, interval: float = 0.5):
        self.interval = interval
        self.counts: dict = {}
        self._stop, self._paused = threading.Event(), threading.Event()
        self._thread = None

    def start(self) -> "GlobalDialogGuard":
        self._thread = threading.Thread(target=self._run, name="DialogGuard", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(2)

    def pause(self) -> None:
        self._paused.set()

    def resume(self) -> None:
        self._paused.clear()

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            if self._paused.is_set():
                continue
            try:
                self.look(screen.raw_grab())
            except Stopped:
                return
            except Exception as e:      # 刷新重启时窗口会没有，等它回来
                screen.log.debug("弹框守护这一次没截到：%s", e)
                time.sleep(1.0)

    def look(self, a) -> None:
        kind, xy = classify(a)
        if xy:
            click(*xy, ui=True)
            self.counts[kind] = self.counts.get(kind, 0) + 1
            say(f"守护关掉{kind}")

"""关弹框。"""
import contextlib
import threading
import time

from pilot.act import screen
from pilot.act.screen import click, say, wait
from pilot.base.stop import Stopped
from pilot.see.dialogs import INVITE_CANCEL, ONE_OK, TALL_OK, TWO_KINDS, classify, dialog_kind, dlg, two_xy, unknown_box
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
    where = {k: two_xy(k, two == "confirm") for k in TWO_KINDS}
    where.update(tall=TALL_OK, one=ONE_OK, invite=INVITE_CANCEL)
    done = []
    to = max(first_to, quiet)
    while len(done) < limit:
        a = wait(lambda b: dialog_kind(b) is not None, to)
        if a is None:
            break
        kind = dialog_kind(a)
        _press(where[kind], a, lambda b: dialog_kind(b) is None)
        done.append((kind, two if kind in TWO_KINDS else "cancel" if kind == "invite" else "ok"))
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
    """后台一直看着，出现单按钮框、胜利结算、人物面板、玩家邀请就关掉。扭蛋时要 pause。两按钮框不碰。

    同一种框 30 秒点了 15 次还在，stuck 就写上是哪种框，模式看到了要刷新重来。没见过的框只存图。
    """

    STUCK_N, STUCK_S = 15, 30.0
    UNKNOWN_GAP_S, UNKNOWN_MAX = 60.0, 30

    def __init__(self, interval: float = 0.25):
        self.interval = interval
        self.counts: dict = {}
        self.stuck = ""
        self._hits: list = []           # 最近点过的 (时间, 种类)
        self._odd, self._odd_t, self._odd_n = False, 0.0, 0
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

    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    def pause(self) -> None:
        self._paused.set()

    def resume(self) -> None:
        self._paused.clear()

    def _run(self) -> None:
        gap = self.interval
        while not self._stop.wait(gap):
            gap = self.interval
            if self._paused.is_set():
                continue
            try:
                kind = self.look(screen.raw_grab())
            except Stopped:
                return
            except Exception as e:      # 刷新重启时窗口会没有，等它回来
                screen.log.debug("弹框守护这一次没截到：%s", e)
                gap = 1.0
                continue
            if kind:                    # 等框消失再看；人物面板挡路，早点复查
                gap = 0.3 if kind == "人物面板" else 0.8

    def look(self, a) -> str:
        """看一帧，关掉了就返回种类，没有是空串。"""
        kind, xy = classify(a)
        if not xy:
            self._note_unknown(a)
            return ""
        click(*xy, ui=True)
        self.counts[kind] = self.counts.get(kind, 0) + 1
        say(f"守护关掉{kind}")
        now = time.time()
        self._hits = [h for h in self._hits if now - h[0] < self.STUCK_S and h[1] == kind] + [(now, kind)]
        if len(self._hits) >= self.STUCK_N:
            self._hits, self.stuck = [], kind
            say(f"{kind}点了 {self.STUCK_N} 次还在，截图 {screen.save('guard_stuck', a)}")
        return kind

    def _note_unknown(self, a) -> None:
        """没见过的框连着两次看到才存，免得存下弹到一半的。"""
        odd = unknown_box(a)
        again, self._odd = odd and self._odd, odd
        if again and self._odd_n < self.UNKNOWN_MAX and time.time() - self._odd_t > self.UNKNOWN_GAP_S:
            self._odd_t, self._odd_n = time.time(), self._odd_n + 1
            say(f"没见过的框，截图 {screen.save('unknown_box', a)}")


_guards: list = []


@contextlib.contextmanager
def dialog_guard(interval: float = 0.25):
    """with dialog_guard() as g: 里面一直有守护。已经有一个在看就共用它，不开第二个。"""
    if _guards:
        yield _guards[-1]
        return
    g = GlobalDialogGuard(interval).start()
    _guards.append(g)
    try:
        yield g
    finally:
        _guards.remove(g)
        g.stop()


@contextlib.contextmanager
def guard_paused():
    """这一段自己处理弹框，守护先别点。没有守护时什么也不做。"""
    held = [g for g in _guards if not g.paused]     # 外层已经停住的由外层放开
    for g in held:
        g.pause()
    try:
        yield
    finally:
        for g in held:
            g.resume()

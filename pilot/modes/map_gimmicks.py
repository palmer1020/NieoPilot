"""进图机关：要先动一下东西才能切图的地方。每一步都看画面或日志，不盲等。"""
import time

from pilot.base.stop import check_stop
from pilot.modes import shared as D

GEM_BOX = (470, 395, 506, 425)
GEM_FROM, GEM_TO = (488, 410), (598, 462)
HOLE_BOX = (560, 440, 650, 500)     # 石盘中间的绿通道：平时约 126，裂开约 177，塌成洞约 104
ENTER_34 = (607, 504)
SAMPLE_S = 0.15


def _pixels(box):
    x0, y0, x1, y1 = box
    return D.grab()[y0:y1, x0:x1].reshape(-1, 3).astype(int)


def wait_gem_stable(timeout_s: float = 10.0, need: int = 5) -> bool:
    """等黄宝石不再闪：黄色占 35% 以上，并且连续 need 次平均色几乎不变。没稳定就拖会拖不动。"""
    end, last, run = time.time() + timeout_s, None, 0
    while time.time() < end:
        check_stop("等黄宝石")
        p = _pixels(GEM_BOX)
        avg = p.mean(0)
        if ((p[:, 0] > 200) & (p[:, 1] > 170) & (p[:, 2] < 90)).mean() < 0.35:
            last, run = None, 0
        else:
            run = run + 1 if last is not None and abs(avg - last).max() <= 3 else 1
            last = avg
        if run >= need:
            return True
        time.sleep(SAMPLE_S)
    return False


def _wait_green(ok, need: int, timeout_s: float) -> bool:
    end, run = time.time() + timeout_s, 0
    while time.time() < end:
        check_stop("看石盘")
        run = run + 1 if ok(_pixels(HOLE_BOX)[:, 1].mean()) else 0
        if run >= need:
            return True
        time.sleep(SAMPLE_S)
    return False


def ensure_cursor_in_game(gx: float, gy: float) -> bool:
    """真鼠标不在游戏窗口里就挪进去，不放回。后台拖动只有真鼠标在窗口里才生效。返回有没有挪。"""
    import win32api
    import win32gui

    game = D.game() if callable(D.game) else D.game
    window = game.window
    x, y = win32api.GetCursorPos()
    left, top, right, bottom = win32gui.GetClientRect(window.hwnd)
    ox, oy = win32gui.ClientToScreen(window.hwnd, (0, 0))
    if ox <= x < ox + right - left and oy <= y < oy + bottom - top:
        return False
    win32api.SetCursorPos(tuple(int(v) for v in window.game_to_screen(gx, gy)))
    time.sleep(0.3)
    return True


def mystery_passage_to_square() -> bool:
    """神秘通道 33 → 精灵广场 34：等黄宝石稳定 → 拖到石盘中间 → 石盘裂开、塌成洞 → 点洞口。日志出 34 算成功。"""
    if not wait_gem_stable():
        D.save("gem_not_stable")
        D.say("33：黄宝石一直没稳定")
        return False
    for _ in range(3):
        ensure_cursor_in_game(*GEM_FROM)
        D.drag(*GEM_FROM, *GEM_TO)
        if _wait_green(lambda g: g > 160, 2, 3.0):
            break
        D.say("33：拖宝石没生效，再拖一次")
    else:
        D.save("gem_drag_fail")
        return False
    if not _wait_green(lambda g: g < 112, 3, 8.0):
        D.save("gem_no_hole")
        D.say("33：石盘没塌成洞")
        return False
    for _ in range(3):
        r = D.reader()
        D.click(*ENTER_34)
        if r.wait_map(34, 5.0):
            return True
    D.save("gem_no_34")
    D.say("33：点洞口 3 次都没进 34")
    return False

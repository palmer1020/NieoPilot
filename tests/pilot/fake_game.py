"""假的游戏：画面由测试自己画，点了哪里都记下来。"""
import types

import numpy as np

from pilot.base.game_log import GameLog


class FakeGame:
    def __init__(self):
        self.screen = np.zeros((700, 1200, 3), np.int32)
        self.clicks = []
        self.on_click = lambda x, y: None
        self.measured = 0
        self.log = GameLog(find_path=lambda: None)
        self.capture = types.SimpleNamespace(grab=lambda: self.screen.copy(), client=lambda: self.screen.copy())
        self.mouse = types.SimpleNamespace(click_background=self._click)
        self.window = types.SimpleNamespace(find_window=lambda: True, measure=self._measure)

    def _click(self, x, y):
        self.clicks.append((x, y))
        self.on_click(x, y)

    def _measure(self, _client):
        self.measured += 1
        return True

    def restart_game(self):
        self.log.feed("resource/login/Login.swf")
        return True

    def paint(self, box, rgb):
        x0, y0, x1, y1 = box
        self.screen[y0:y1, x0:x1] = rgb

    def clear(self):
        self.screen[:] = 0

    def enter_map(self, n):
        self.log.feed(f"avm_trace: [URL] resource/map/{n}.swf")


def draw_one(game, word=(255, 255, 255)):
    """单按钮框。word 换颜色就当是另一个框。"""
    game.paint((400, 250, 800, 480), (255, 255, 255))
    game.paint((500, 330, 700, 380), word)
    game.paint((550, 425, 650, 455), (60, 140, 220))


def draw_two(game):
    game.paint((400, 250, 800, 480), (255, 255, 255))
    game.paint((480, 420, 550, 455), (170, 195, 220))
    game.paint((650, 420, 720, 455), (124, 152, 182))


def draw_two2(game, invite=False):
    """仓库、逃跑用的左右框；邀请框的左按钮更靠左。"""
    game.paint((400, 250, 800, 480), (255, 255, 255))
    left, right = (447, 645) if invite else (459, 640)
    for x in (left, right):
        game.paint((x, 415, x + 108, 465), (60, 140, 220))


def draw_two_low(game):
    """苏克兑换次数那种高一点的左右框。"""
    game.paint((400, 250, 800, 520), (255, 255, 255))
    for x in (450, 640):
        game.paint((x, 460, x + 98, 492), (60, 140, 220))


def draw_person(game):
    """2.1.1 的人物资料面板，颜色取自真画面。"""
    for (x, y), rgb in (((722, 157), (27, 126, 226)), ((700, 215), (255, 255, 255)),
                        ((560, 278), (26, 103, 158)), ((470, 380), (255, 255, 255))):
        game.paint((x - 5, y - 5, x + 5, y + 5), rgb)

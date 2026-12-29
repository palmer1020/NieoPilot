"""点击以外的动作：悬停、拖动、打字。"""
from pilot.act import screen
from pilot.base.keyboard import Keyboard
from pilot.base.stop import check_stop


def hover(x, y) -> None:
    check_stop("悬停")
    screen.game().mouse.hover_background(x, y)


def drag(x0, y0, x1, y1) -> None:
    check_stop("拖动")
    screen.game().mouse.drag_background(x0, y0, x1, y1)


def _keyboard() -> Keyboard:
    check_stop("打字")
    return Keyboard(screen.game().window)


def type_text(text: str, clear: int = 0) -> None:
    _keyboard().type_text(text, clear)


def paste_text(text: str, clear: int = 0) -> None:
    _keyboard().paste_text(text, clear)


def type_digits(digits: str, clear: int = 0) -> None:
    _keyboard().type_digits(digits, clear)

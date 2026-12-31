"""仓库、背包二还原、悬停和打字。"""
import types

import numpy as np
import pytest

from pilot.act import hands, storage
from pilot.base import keyboard
from pilot.modes import bag_two, release, shared


def test_every_shared_name_exists():
    """入口表里写的名字都要真的有，不然到游戏里才会出错。"""
    for name in shared.SOURCES:
        assert getattr(shared, name) is not None, name


def test_first_page_stops_when_number_stops_changing(game, monkeypatch):
    monkeypatch.setattr(storage.time, "sleep", lambda s: None)
    page = [4]

    def paint():
        game.paint(storage.PAGE_BOX, (page[0] * 20,) * 3)

    def prev(x, y):
        page[0] = max(1, page[0] - 1)
        paint()
    paint()
    game.on_click = prev
    assert storage.sto_first_page() and page == [1]


def test_storage_open_by_panel_color():
    """不靠小图：面板底色都在才算开着，少一处就不算。"""
    a = np.zeros((700, 1200, 3), int)
    for (x, y), color in storage.PANEL.items():
        assert not storage.storage_open(a)
        a[y - 5:y + 6, x - 5:x + 6] = color
    assert storage.storage_open(a)


def test_close_storage_until_really_closed(monkeypatch):
    clicks = []
    monkeypatch.setattr(storage, "storage_open", lambda a=None: len(clicks) < 2)
    monkeypatch.setattr(storage, "click", lambda x, y, ui: clicks.append((x, y)))
    monkeypatch.setattr(storage, "wait", lambda f, to: None)
    assert storage.close_storage() and clicks == [storage.CLOSE] * 2


def test_empty_bag2(monkeypatch):
    pets = ["红", "粉", "黄"]
    monkeypatch.setattr(storage.time, "sleep", lambda s: None)
    monkeypatch.setattr(storage, "grab", lambda: None)
    monkeypatch.setattr(storage, "dlg", lambda a: False)
    monkeypatch.setattr(storage, "click", lambda *a, **k: None)
    monkeypatch.setattr(storage, "slot_colors", lambda a: (pets + [None] * 6)[:6])
    monkeypatch.setattr(storage, "ck", lambda key: pets.pop(0))
    assert storage.bag2_empty_all() and pets == []


@pytest.mark.parametrize("elite, ok", [([1, 309, 303, 568, 306, 599, 597, 2], True), ([309, 303, 568, 306, 599], False)])
def test_restore_bag2(monkeypatch, elite, ok):
    """取走一只后面的会往前挪；只拿名单里的 6 只。"""
    pets, sel, bag = list(elite), [None], []

    def cell_id(k):
        sel[0] = k
        return pets[k] if k < len(pets) else None

    def click(x, y):
        if (x, y) == bag_two.PUT_IN_BAG:
            bag.append(pets.pop(sel[0]))
    monkeypatch.setattr(bag_two.time, "sleep", lambda s: None)
    monkeypatch.setattr(release, "open_storage", lambda: True)
    monkeypatch.setattr(release, "cell_id", cell_id)
    monkeypatch.setattr(release, "cell_colors", lambda a: ["红"] * len(pets) + [None] * (28 - len(pets)))
    for name, f in {"click": click, "grab": lambda: None, "save": lambda *a: None, "say": lambda *a: None,
                    "wait": lambda f, to: 1, "dlg": None, "clear_dialogs": lambda **k: 1,
                    "close_storage": lambda: True}.items():
        monkeypatch.setitem(vars(shared), name, f)
    assert bag_two.restore_bag2() is ok
    assert set(bag) == set(bag_two.TEAM) & set(elite)


def test_type_digits_clears_first(monkeypatch):
    keys = []
    monkeypatch.setitem(__import__("sys").modules, "win32con", types.SimpleNamespace(VK_END=35, VK_BACK=8))
    monkeypatch.setattr(keyboard.Keyboard, "_key", lambda self, vk, ch="": keys.append(vk))
    keyboard.Keyboard(None).type_digits("50", clear=2)
    assert keys == [35, 8, 8, ord("5"), ord("0")]


def test_hands_use_this_game(game):
    moved = []
    game.mouse.hover_background = lambda x, y: moved.append((x, y))
    game.mouse.drag_background = lambda *a: moved.append(a)
    hands.hover(1, 2)
    hands.drag(1, 2, 3, 4)
    assert moved == [(1, 2), (1, 2, 3, 4)]

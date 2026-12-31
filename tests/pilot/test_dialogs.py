import time

import pytest

from pilot.act import dialogs, screen
from pilot.see import dialogs as see
from tests.pilot.fake_game import draw_one, draw_person, draw_two, draw_two2, draw_two_low


def test_kinds(game):
    assert see.classify(screen.grab()) == (None, None)
    draw_one(game)
    assert see.classify(screen.grab()) == ("1and1", see.ONE_OK)
    draw_two(game)
    assert see.dialog_kind(screen.grab()) == "two"
    assert see.classify(screen.grab()) == ("两按钮", None)


def test_clear_dialogs_stacked(game):
    """三个框叠着弹：点掉一个马上露出下一个。"""
    left = [(10, 10, 10), (200, 0, 0), (0, 0, 200)]
    draw_one(game, left[0])

    def press(x, y):
        left.pop(0)
        game.clear()
        if left:
            draw_one(game, left[0])

    game.on_click = press
    assert dialogs.clear_dialogs(quiet=0.2) == 3
    assert game.clicks == [see.ONE_OK] * 3


@pytest.mark.parametrize("two, xy", [("confirm", see.TWO_OK), ("cancel", see.TWO_CANCEL)])
def test_handle_two_buttons(game, two, xy):
    draw_two(game)
    game.on_click = lambda x, y: game.clear()
    assert dialogs.handle_dialogs(two=two, quiet=0.2) == [("two", two)]
    assert game.clicks == [xy]


def test_invite_is_never_accepted(game):
    draw_two2(game)
    assert see.dialog_kind(screen.grab()) == "two2"
    draw_two2(game, invite=True)
    assert see.dialog_kind(screen.grab()) == "invite"
    game.on_click = lambda x, y: game.clear()
    assert dialogs.handle_dialogs(two="confirm", quiet=0.2) == [("invite", "cancel")]
    assert game.clicks == [see.INVITE_CANCEL]


def test_talk_panel(game):
    assert not see.talk_open(screen.grab())
    game.paint((188, 430, 1032, 620), (30, 135, 215))
    game.paint((225, 455, 1000, 590), (47, 57, 60))
    assert see.talk_open(screen.grab())


def test_guard_leaves_two_buttons_alone(game):
    guard = dialogs.GlobalDialogGuard()
    draw_two(game)
    guard.look(screen.grab())
    assert game.clicks == []
    draw_one(game)
    guard.look(screen.grab())
    assert game.clicks == [see.ONE_OK]


def test_missing_template_is_not_a_match(game):
    assert not see.pet_card(screen.grab())


def test_victory_box(game):
    """颜色取自 2.1.1 的真画面。「确认」两个字的粗细每台电脑不同，不能拿字的位置来认。"""
    game.paint((425, 340, 770, 480), (200, 243, 255))
    game.paint((555, 275, 640, 315), (255, 230, 0))
    game.paint((550, 430, 648, 450), (151, 192, 248))
    game.paint((550, 450, 648, 470), (13, 105, 197))
    game.paint((575, 440, 625, 460), (255, 255, 255))
    assert see.classify(screen.grab()) == ("胜利结算", see.VICTORY_CONFIRM)


def test_shop_cards_are_not_a_dialog(game):
    """实验室商店：白卡片和蓝色道具图标正好落在单按钮框的检查点上。"""
    game.paint((235, 60, 965, 620), (168, 208, 230))
    for x in (287, 412, 537, 662, 787):
        for y in (122, 266, 409):
            game.paint((x, y, x + 116, y + 131), (255, 255, 255))
    game.paint((575, 420, 612, 455), (90, 170, 230))
    assert see.classify(screen.grab()) == (None, None)


@pytest.mark.parametrize("two, xy", [("confirm", see.TWO_LOW_OK), ("cancel", see.TWO_LOW_CANCEL)])
def test_low_two_buttons(game, two, xy):
    draw_two_low(game)
    assert see.dialog_kind(screen.grab()) == "two_low"
    game.on_click = lambda x, y: game.clear()
    assert dialogs.handle_dialogs(two=two, quiet=0.2) == [("two_low", two)]
    assert game.clicks == [xy]


def test_guard_closes_person_panel(game):
    draw_person(game)
    assert dialogs.GlobalDialogGuard().look(screen.grab()) == "人物面板"
    assert game.clicks == [see.PERSON_PANEL_CLOSE]


def test_guard_reports_a_box_that_never_closes(game):
    g = dialogs.GlobalDialogGuard()
    draw_one(game)
    for _ in range(g.STUCK_N):
        assert not g.stuck
        g.look(screen.grab())
    assert g.stuck == "1and1"


def test_guard_saves_unknown_box_without_clicking(game, tmp_path):
    game.paint((400, 250, 800, 480), (255, 255, 255))
    game.paint((700, 425, 780, 455), (60, 140, 220))
    g = dialogs.GlobalDialogGuard()
    for _ in range(4):
        assert g.look(screen.grab()) == ""
    assert game.clicks == []
    assert len(list((tmp_path / "shots").rglob("*unknown_box.png"))) == 1


def test_guard_runs_in_background_and_can_pause(game):
    game.on_click = lambda x, y: game.clear()
    with dialogs.dialog_guard(0.02) as g:
        with dialogs.dialog_guard() as same:
            assert same is g
        with dialogs.guard_paused():
            time.sleep(0.1)
            draw_one(game)
            time.sleep(0.2)
            assert game.clicks == []
        for _ in range(100):
            if game.clicks:
                break
            time.sleep(0.02)
    assert game.clicks == [see.ONE_OK]

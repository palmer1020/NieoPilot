import json

import pytest

from pilot.act import bag, screen
from pilot.base.points import point
from pilot.see.colors import PAL
from tests.pilot.fake_game import draw_one

BAG1 = ["橄榄", "红", "黄", "粉", "亮紫", "亮蓝"]


class FakeBag:
    """照真游戏的反应画背包。"""

    def __init__(self, game, following=False):
        self.game, self.open, self.n, self.selected, self.following, self.dialog = game, False, 1, 1, following, False
        self.pets = {1: list(BAG1), 2: ["红", "粉", "亮紫", "橄榄", "亮蓝", "黄"]}
        self.recovered = []
        game.on_click = self.press
        self.draw()

    def draw(self):
        g = self.game
        g.clear()
        if not self.open:
            return
        for box, rgb in bag.OPEN_PROBES:
            g.paint(box, rgb)
        for (x, y), color in zip(bag.SLOT_ICON.values(), self.pets[self.n]):
            g.paint((x - 20, y - 15, x + 20, y + 15), PAL[color])
        g.paint(bag.SELECTED_BOX[self.selected], (246, 250, 21))
        color = self.pets[self.n][self.selected - 1]
        g.paint(bag.AVATAR_BOX, PAL[color])
        box, _has, which = bag.BAG_PROBES[color]
        marks = {"_orange": (250, 120, 20), "_red": (220, 20, 20), "_green": (60, 200, 60), "_pink": (250, 100, 200)}
        if which == self.n:
            g.paint(box, marks[_has.__name__])
        if self.dialog:
            draw_one(g)

    def press(self, x, y):
        at = {point("精灵背包." + k): k for k in ("切换精灵背包", "精灵恢复", "设为首发", "身边跟随", "关闭精灵背包")}
        slots = {point("精灵背包.精灵" + n): i + 1 for i, n in enumerate(bag.SLOT_NAMES)}
        what = at.get((x, y))
        if self.dialog:
            self.dialog = False
        elif (x, y) == point("新系统.精灵背包"):
            self.open = True
        elif (x, y) in slots:
            self.selected = slots[x, y]
        elif what == "切换精灵背包":
            self.n, self.selected = 3 - self.n, 1
        elif what == "精灵恢复":
            self.recovered.append(self.selected)
            self.dialog = True
        elif what == "设为首发":
            pets = self.pets[self.n]
            pets.insert(0, pets.pop(self.selected - 1))
            self.selected = 1
        elif what == "身边跟随":
            self.following = not self.following
            self.open = not self.following
        elif what == "关闭精灵背包":
            self.open = False
        self.draw()


@pytest.mark.parametrize("was_following", [False, True])
def test_follow_fish(game, was_following):
    """原来就在跟随时，第一下是收回，要再点一下。"""
    fake = FakeBag(game, was_following)
    assert bag.follow_fish()
    assert fake.following and not fake.open


def test_prep_pets_in_one_opening(game):
    fake = FakeBag(game)
    fake.pets[1] = ["红", "橄榄", "黄", "粉", "亮紫", "亮蓝"]
    assert bag.prep_pets(bag=1, heal=["斯特尔", "该隐"], lead="斯特尔", follow="鱼龙王")
    assert fake.recovered == [2, 5]
    assert fake.pets[1][0] == "橄榄"
    assert fake.following
    assert game.clicks.count(point("新系统.精灵背包")) == 1
    with open(bag.pp_file()) as f:
        assert json.load(f) == {"3": 0, "4": 0}


def test_which_bag(game):
    fake = FakeBag(game)
    assert bag.open_bag()
    for n in (2, 1):
        assert bag.bag_to(n)
        for slot in range(1, 7):
            fake.selected = slot
            fake.draw()
            assert bag.which_bag() == n
        assert bag.bag_ok(n)


def test_repeated_color_means_bag_two(game):
    fake = FakeBag(game)
    fake.open, fake.pets[1] = True, ["灰", "灰", "灰", "灰", "灰", "蓝绿"]
    fake.selected = 1
    bag.BAG_PROBES["灰"] = bag.BAG_PROBES["黄"]
    try:
        fake.draw()
    finally:
        del bag.BAG_PROBES["灰"]
    assert bag.which_bag() == 2


def test_missing_pet_fails(game):
    fake = FakeBag(game)
    fake.pets[1][5] = "黄"
    fake.pets[2] = fake.pets[1]
    fake.open = True
    fake.draw()
    assert bag.slot_of("鱼龙王", to=0.2) is None
    assert bag.slot_colors(screen.grab()).count("黄") == 2


def test_recover_goes_to_another_slot_when_stuck(game):
    """真机有过一次：同一格连点恢复都没出框，换过格子才正常。"""
    fake = FakeBag(game)
    fake.open, fake.selected = True, 3
    fake.draw()
    normal, stuck = fake.press, [True]

    def press(x, y):
        if (x, y) == point("精灵背包.精灵恢复") and stuck[0]:
            return
        if (x, y) == point("精灵背包.精灵一"):
            stuck[0] = False
        normal(x, y)

    game.on_click = press
    assert bag.recover_slot(3)
    assert fake.recovered == [3]


# --- 登录后的背包流程

def test_check_bags_in_one_opening(game):
    fake = FakeBag(game)
    fake.pets[1] = ["红", "橄榄", "黄", "粉", "亮紫", "亮蓝"]
    assert bag.check_bags(heal=["斯特尔", "该隐"], bag2=True)
    assert fake.recovered == [2, 5] and fake.pets[1][0] == "橄榄"
    assert fake.n == 1 and fake.following
    assert game.clicks.count(point("新系统.精灵背包")) == 1
    assert game.clicks.count(point("精灵背包.身边跟随")) == 1


def test_wrong_bag_one_is_reported_not_emptied(game, monkeypatch):
    monkeypatch.setattr(bag, "refill_bag1", None)
    fake = FakeBag(game)
    fake.pets[1][4] = "绿"               # 六种颜色都不同，但该隐不在
    assert not bag.check_bags(heal=["斯特尔"], repair=lambda: pytest.fail("背包一不许自动换"))
    assert not fake.recovered and not fake.following and not fake.open


def test_missing_pet_is_taken_from_storage(game, monkeypatch):
    fake = FakeBag(game)
    right, fake.pets[1] = fake.pets[1], ["橄榄", "红", "黄", "粉", "绿", "亮蓝"]

    def refill():
        assert fake.open and fake.n == 1
        fake.pets[1] = right
        fake.draw()
        return True

    monkeypatch.setattr(bag, "refill_bag1", refill)
    assert bag.check_bags() and fake.following


def test_wrong_bag_two_is_repaired_when_needed(game):
    fake = FakeBag(game)
    right, fake.pets[2] = fake.pets[2], ["灰", "粉", "亮紫", "橄榄", "亮蓝", "黄"]
    bag.BAG_PROBES["灰"] = bag.BAG_PROBES["红"]
    try:
        assert not bag.check_bags(bag2=True)
        assert bag.check_bags()             # 用不到背包二的模式不看它
        fake.following = False

        def repair():
            assert fake.open and fake.n == 2
            fake.pets[2] = right
            fake.draw()
            return True

        assert bag.check_bags(bag2=True, repair=repair) and fake.n == 1 and fake.following
    finally:
        del bag.BAG_PROBES["灰"]


def test_other_accounts_are_not_checked(game, monkeypatch):
    fake = FakeBag(game)
    fake.pets[1] = ["绿", "粉", "红", "灰", "黄", "蓝绿"]
    bag.BAG_PROBES["绿"] = bag.BAG_PROBES["红"]
    try:
        monkeypatch.setenv("NIEO_INSTANCE", "alt")
        assert bag.check_bags(heal=["斯特尔"]) and fake.following and fake.selected == 2 and fake.recovered == [1]
        game.clicks.clear()
        monkeypatch.setenv("NIEO_INSTANCE", "alt3")
        assert bag.check_bags() and not game.clicks
    finally:
        del bag.BAG_PROBES["绿"]

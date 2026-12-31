import datetime as dt

import numpy as np
import pytest

from pilot.act import login, screen
from pilot.base.points import point

UID = np.random.default_rng(1).integers(0, 255, (14, 60, 3))
THREE = np.random.default_rng(2).integers(0, 255, (16, 12, 3))


class FakeLogin:
    """开始页 → 选账号 → 选服务器 → 进图。"""

    def __init__(self, game, card=1, server=2):
        self.game, self.card, self.server, self.page, self.on = game, card, server, "开始", set()
        game.on_click = self.press
        self.draw()

    def stamp(self, image, x, y):
        h, w = image.shape[:2]
        self.game.screen[y - h // 2:y - h // 2 + h, x - w // 2:x - w // 2 + w] = image

    def draw(self):
        g = self.game
        g.clear()
        if self.page == "选账号":
            self.stamp(UID, login.CARD_X[self.card], 110)
        elif self.page == "选服务器":
            x, y = point("新系统.登录探针")
            g.paint((x - 5, y - 5, x + 5, y + 5), login.LOGIN_BLUE)
            self.stamp(THREE, *login.SERVER_DIGIT_XY[self.server])
        elif self.page == "地图":
            for key, (x, y) in login.SWITCHES.items():
                g.paint((x - 3, y - 3, x + 3, y + 3), (230, 90, 30) if key in self.on else (240, 200, 40))

    def press(self, x, y):
        if self.page == "开始" and (x, y) == point("新系统.开始"):
            self.page = "选账号"
        elif self.page == "选账号" and (x, y) == (login.CARD_X[self.card], 280):
            self.page = "登录中"
        elif self.page == "登录中" and (x, y) == point("新系统.登录"):
            self.page = "选服务器"
        elif self.page == "选服务器" and (x, y) == point(login.SERVER_KEYS[self.server]):
            self.page = "地图"
            self.game.enter_map(1)
        elif self.page == "地图":
            for key in login.SWITCHES:
                if (x, y) == point(key):
                    self.on ^= {key}
        self.draw()


@pytest.fixture
def images(tmp_path, monkeypatch):
    from PIL import Image

    monkeypatch.setattr(login, "LOCAL_DIR", str(tmp_path / "local"))
    (tmp_path / "local" / "accounts").mkdir(parents=True)
    Image.fromarray(UID.astype("uint8")).save(tmp_path / "local" / "accounts" / "main.png")
    Image.fromarray(THREE.astype("uint8")).save(tmp_path / "local" / "server_digit_3.png")
    return tmp_path / "local"


@pytest.mark.parametrize("card, server", [(0, 0), (1, 2), (2, 1)])
def test_refresh_to_shield(game, images, card, server):
    fake = FakeLogin(game, card, server)
    assert login.refresh_to_shield()
    assert screen.last_map() == 1
    assert fake.on == set(login.SWITCHES)
    assert game.measured == 1
    assert not login.nier_restart_due()
    assert login.nier_restart_due(dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=2))


def test_switch_already_on_is_left_alone(game, images):
    fake = FakeLogin(game)
    fake.on = {"新系统.屏蔽"}
    assert login.login_only()
    assert fake.on == set(login.SWITCHES)


def test_never_guesses_the_account(game, images):
    """少了本机截图就不点账号。"""
    (images / "accounts/main.png").unlink()
    fake = FakeLogin(game)
    assert not login.login_only()
    assert fake.page == "选账号"


def test_unknown_server_takes_the_first_place(game, images, monkeypatch):
    """认不出 3 号服就点第一个位置；测试服认不出不点。"""
    (images / "server_digit_3.png").unlink()
    fake = FakeLogin(game, server=0)
    assert login.login_only() and screen.last_map() == 1
    monkeypatch.setenv("NIEO_SERVER", "2")
    assert login._find_server() is None and fake.server == 0


def test_wrong_account_card_is_not_clicked(game, images):
    fake = FakeLogin(game)
    fake.stamp = lambda image, x, y: None       # 页面上没有本号的卡片
    fake.draw()
    assert not login._pick_account(to=0.5)
    assert game.clicks == []


@pytest.mark.parametrize("page", ["登录中", "选服务器"])
def test_server_down_does_not_restart_again(game, images, page):
    fake = FakeLogin(game)
    restarts = []
    restart, press = game.restart_game, game.on_click
    game.restart_game = lambda: restarts.append(1) or restart()

    def click(x, y):
        if fake.page == page:
            game.log.feed("ERROR Connection to game.example:1234 timed out")
        else:
            press(x, y)

    game.on_click = click
    assert not login.refresh_to_shield()
    assert restarts == [1]


def test_reconnect_order(monkeypatch):
    did = []
    monkeypatch.setattr(login, "refresh_to_shield", lambda: did.append("刷新") or True)
    monkeypatch.setattr(login, "check_bags", lambda **k: did.append(("背包", k["follow"])) or True)
    assert login.reconnect(after_follow=lambda: did.append("计时"))
    assert did == ["刷新", ("背包", "鱼龙王"), "计时"]
    did.clear()
    assert login.mode_start()
    assert did == ["刷新", ("背包", "鱼龙王")]
    did.clear()
    assert not login.reconnect(check=lambda: "缺东西", tries=2)
    assert did == ["刷新", "刷新"]


def test_password_page_goes_back(game, images, monkeypatch):
    """停在账号密码页：点「返回」回到开始页再走，不输密码。"""
    fake = FakeLogin(game)
    fake.page = "密码"
    fake.draw()
    press = game.on_click

    def click(x, y):
        if fake.page == "密码" and (x, y) == login.LOGIN_BACK:
            fake.page = "开始"
        press(x, y)

    game.on_click = click
    pick = login._pick_account
    monkeypatch.setattr(login, "_pick_account", lambda: pick(to=1.0))
    assert login.login_only()
    assert login.LOGIN_BACK in game.clicks


def test_back_online_only_when_kicked(game, monkeypatch):
    did = []
    monkeypatch.setattr(login, "reconnect", lambda **kw: did.append(kw) or True)
    game.enter_map(5)
    assert login.back_online(lead=None) and did == []
    game.log.feed("resource/login/Login.swf")
    assert login.kicked()
    assert login.back_online(lead=None) and did == [{"lead": None}]


def test_switch_on_colours():
    """2026-12-31 实测：屏蔽开 254,69,0；静音开 168,36,0；关着是 254,204,2 和 250,225,13。"""
    import numpy as np

    for colour, on in (((254, 69, 0), True), ((168, 36, 0), True), ((254, 204, 2), False), ((250, 225, 13), False)):
        assert login._switch_on(np.array([[colour]], dtype=np.uint8), (0, 0)) is on

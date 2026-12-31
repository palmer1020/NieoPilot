"""启动游戏和登录的命令。

    python -m pilot.run.login open       启动游戏；已经开着就接上，放到游戏屏最大化
    python -m pilot.run.login refresh    刷新登录：重启游戏，登录，打开屏蔽和静音
    python -m pilot.run.login restart    仅刷新：重启游戏，停在登录页
    python -m pilot.run.login login      仅登录：游戏已经停在登录页
"""
import argparse
import logging
import sys

from pilot.act import login, screen
from pilot.base import screens
from pilot.base.capture import CaptureError
from pilot.base.stop import Stopped


def open_game() -> bool:
    g = screen.game()
    if not g.launch_game():
        return False
    screens.maximize_game_on_right(g.window.hwnd)
    return True


def login_now() -> bool:
    if not screen.game().connect():
        screen.say("没找到游戏窗口，先启动游戏")
        return False
    return login.login_only()


DO = {"open": ("启动游戏", open_game), "refresh": ("刷新登录", login.refresh_to_shield),
      "restart": ("仅刷新", login.refresh_only), "login": ("仅登录", login_now)}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=list(DO))
    name, do = DO[p.parse_args(argv).what]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
    try:
        ok = do()
    except Stopped as e:
        screen.say(f"已停止（停在：{e}）")
        return 1
    except login.ServerDown:
        screen.say("连不上游戏服务器，过一阵再试")
        return 1
    except (CaptureError, FileNotFoundError) as e:
        screen.say(e)
        return 1
    screen.say(f"{name}{'完成' if ok else '没成功'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

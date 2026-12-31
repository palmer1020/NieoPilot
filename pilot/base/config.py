"""所有路径和画布尺寸都在这里，别的文件只引用，不自己拼。

随电脑变的只有一个：nieo 文件夹，里面有 NieoGame，Pilot 也可以放进去。游戏程序和游戏资源都从它推。
"""
import json
import os

from pilot.base.store import write_json

PILOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(PILOT_DIR)
DATA_DIR = os.path.join(PILOT_DIR, "data")
POINTS_DIR = os.path.join(DATA_DIR, "points")
MAPS_DIR = os.path.join(DATA_DIR, "maps")
TEMPLATES_DIR = os.path.join(DATA_DIR, "templates")
LOGS_DIR = os.path.join(ROOT, "logs")
SHOT_DIR = os.path.join(ROOT, "screenshots")

# 本机才有、不提交的
LOCAL_FILE = os.path.join(PILOT_DIR, "local.json")
LOCAL_DIR = os.path.join(PILOT_DIR, "local")

# 游戏和认字软件自己定的位置，每台电脑都一样
GAME_LOG_DIR = os.path.join(os.environ.get("LOCALAPPDATA", ""), "nieo", "log")
TESSERACT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

WINDOW_TITLE = "尼尔号"
GAME_LOGIC_W = 1200
GAME_LOGIC_H = 700


def load_local(path: str = LOCAL_FILE) -> dict:
    """本机配置；没有这个文件就是空的。"""
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _has_game(folder: str) -> bool:
    return os.path.isfile(os.path.join(folder, "NieoGame", "Nieo.exe"))


def nieo_dir(local=None, env=None, root: str = ROOT) -> str:
    """nieo 文件夹。local.json 写了 "nieo" 就只认它；没写就看 Pilot 是不是放在里面，再看默认安装位置。"""
    local = load_local() if local is None else local
    env = os.environ if env is None else env
    if local.get("nieo"):
        places = [local["nieo"]]
    else:
        places = [os.path.dirname(root), os.path.join(env.get("LOCALAPPDATA", ""), "Programs", "nieo")]
    for place in places:
        if _has_game(place):
            return os.path.abspath(place)
    raise FileNotFoundError(f"这里没有 NieoGame\\Nieo.exe：{'、'.join(places)}。请在 pilot/local.json 里写 nieo 文件夹的位置，或在界面上点「定位游戏」")


def save_nieo_dir(picked: str) -> str:
    """把选好的文件夹记进 local.json，返回记下的位置。选到里面的 NieoGame 也行；里面没有游戏就抛错，不记。"""
    for folder in (picked, os.path.dirname(picked)):
        if _has_game(folder):
            folder = os.path.abspath(folder)
            write_json(LOCAL_FILE, {**load_local(LOCAL_FILE), "nieo": folder})
            return folder
    raise FileNotFoundError(f"{picked} 里没有 NieoGame\\Nieo.exe，请选装着 NieoGame 的那个文件夹")


def game_path() -> str:
    return os.path.join(nieo_dir(), "NieoGame", "Nieo.exe")


def resource_dir() -> str:
    """游戏资源，所有 swf 都在这下面。"""
    return os.path.join(nieo_dir(), "NieoGame", "NieoData", "resource")

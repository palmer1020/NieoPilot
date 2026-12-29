"""路径和画布尺寸。每台电脑不同的东西写在 pilot/local.json（不提交）。"""
import json
import os

PILOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(PILOT_DIR)
DATA_DIR = os.path.join(PILOT_DIR, "data")
REGIONS_DIR = os.path.join(DATA_DIR, "regions")
LOCAL_FILE = os.path.join(PILOT_DIR, "local.json")

WINDOW_TITLE = "尼尔号"
GAME_LOGIC_W = 1200
GAME_LOGIC_H = 700


def load_local(path: str = LOCAL_FILE) -> dict:
    """本机配置；没有这个文件就是空的。"""
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def game_path(local=None, env=None) -> str:
    """Nieo.exe 的位置：环境变量 NIEO_GAME_PATH > local.json 的 game_path > 常见安装位置。都不存在时抛错。"""
    local = load_local() if local is None else local
    env = os.environ if env is None else env
    programs = os.path.join(env.get("LOCALAPPDATA", ""), "Programs")
    candidates = [
        env.get("NIEO_GAME_PATH", "").strip().strip('"'),
        local.get("game_path", ""),
        os.path.join(programs, "nieo", "NieoGame", "Nieo.exe"),
        os.path.join(programs, "NewNieo", "NewNieoGame", "Nieo.exe"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return os.path.abspath(path)
    raise FileNotFoundError("找不到 Nieo.exe，请在 pilot/local.json 里写 game_path")

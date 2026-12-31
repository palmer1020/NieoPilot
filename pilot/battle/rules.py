"""对战规则：看到什么颜色用什么打法、先扔哪种胶囊、什么时候该去扭蛋。名单在 data/battle.json。"""
import json
import os
import time
from typing import Dict, List, Optional

from pilot.act import screen
from pilot.base import accounts
from pilot.base.config import DATA_DIR
from pilot.base.log_lines import first_map_id_in_line, sound_id
from pilot.base.stop import instance

with open(os.path.join(DATA_DIR, "battle.json"), encoding="utf-8") as _f:
    _DATA = json.load(_f)

FLEE_RARE, STAY_RARE = set(_DATA["flee_rare"]), set(_DATA["stay_rare"])
OURS: Dict[str, str] = _DATA["ours"]
PP_MAX = {int(k): v for k, v in _DATA["pp_max"].items()}
CTRL_PP = _DATA["control_pp"]               # 该隐灵魂干涉的 PP
DAR_CAPSULE_ORDER = ["超能", "无敌"]

GACHA_FLAG = os.path.join(accounts.LOGS_DIR, "gacha_flag.json")
GACHA_RECORD = os.path.join(accounts.LOGS_DIR, "gacha_records.jsonl")
CAP_SEEN = os.path.join(accounts.LOGS_DIR, "capsule_seen.json")


def plan_for(color: Optional[str], first_half: bool, mode: Optional[str] = None) -> str:
    """敌方颜色 → 打法。first_half：在线不满 12 小时。mode="rare" 是稀有模式。"""
    if color is None:
        return "escape"
    if color == "青":
        return "nieo"
    if color == "亮紫":
        return "dar"
    if color in FLEE_RARE:
        return "flee_rare"
    if color in STAY_RARE:
        return "stay_rare"
    big = color in ("红", "墨绿")
    if mode == "rare" and big:              # 乌索图的 312 只击败不捕捉，不看在线时长
        return "skill3"
    if not first_half:
        return "escape"
    return "skill3" if big else "skill4"


def helpers(plan: str) -> List[str]:
    """斯特尔自爆以后依次换谁上。"""
    names = {"nieo": ["艾菲德斯"], "flee_rare": ["吉米丽娅", "该隐"], "stay_rare": ["吉米丽娅", "该隐"]}
    return [OURS[n] for n in names.get(plan, ["艾菲德斯", "该隐", "吉米丽娅"])]


def recover_after(plan: str) -> List[str]:
    """打完要恢复谁。达尔不自爆，不用恢复。"""
    return [OURS["斯特尔"], *helpers(plan)] if plan in ("nieo", "flee_rare", "stay_rare") else []


def rare_species_now() -> Optional[int]:
    """这一场的稀有是几号：游戏日志里最后一次进图之后的叫声。"""
    path = accounts.instance_log()
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - 400_000))
            lines = f.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        if first_map_id_in_line(line) is not None:
            return None         # 再往前是上一只的
        if sound_id(line) is not None:
            return sound_id(line)
    return None


def capsule_order_for(pid: Optional[int], color: Optional[str], plan: str, home: Optional[int]) -> List[str]:
    """尼奥和奇塔先扔黄，其他先扔橙。先扔的用完换另一种，两种都没了再绿、紫、蓝。"""
    yellow = plan == "nieo" or pid in _DATA["yellow_first"] or color in _DATA["yellow_first_at"].get(str(home), [])
    return (["黄", "橙"] if yellow else ["橙", "黄"]) + ["绿", "紫", "蓝"]


def set_gacha_flag(reason: str) -> None:
    """立个标记，两场之间去扭蛋。"""
    if not os.path.exists(GACHA_FLAG):
        os.makedirs(accounts.LOGS_DIR, exist_ok=True)
        with open(GACHA_FLAG, "w", encoding="utf-8") as f:
            json.dump({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "reason": reason}, f, ensure_ascii=False)


def check_gacha_trigger(slots: dict) -> None:
    """黄或橙从有到没有，就该去扭蛋。扭完还是没有的那种不再立，免得来回跑。只有大号扭。"""
    if instance() != "main":
        return
    try:
        with open(CAP_SEEN, encoding="utf-8") as f:
            seen = json.load(f)
    except (OSError, ValueError):
        seen = {}
    last_gacha = os.path.getmtime(GACHA_RECORD) if os.path.exists(GACHA_RECORD) else 0.0
    for n in ("黄", "橙"):
        if n in slots:
            seen[n] = time.time()
        elif seen.get(n, time.time()) > last_gacha:
            screen.say(f"{n}胶囊用完了，两场之间去扭蛋")
            set_gacha_flag(f"{n}胶囊用完")
    os.makedirs(accounts.LOGS_DIR, exist_ok=True)
    with open(CAP_SEEN, "w", encoding="utf-8") as f:
        json.dump(seen, f, ensure_ascii=False)

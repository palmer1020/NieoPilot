"""尼奥每晚统计：尼奥、闪光皮皮、尼尔、普通精灵分开数。不看掉落。

    python -m pilot.modes.nieo_stats [月日] [号]      例如 1230 main，不写就是今天的大号

每打完一场 record() 往 logs/fights/<号>_<月日>.jsonl 记一行；统计写进 logs/nieo_stats_<号>_<月日>.json 和 .txt。
月日按尼尔日算，凌晨 6 点前算前一天。只数北京 20 点以后的尼奥模式。
"""
import collections
import json
import os
import sys

from pilot.base import accounts, clock
from pilot.base.stop import instance

CLASSES = {"青": "尼奥(416)", "橄榄": "闪光皮皮(164)", "粉": "尼尔(77)", "紫": "普通", "绿": "普通", "红": "普通", "墨绿": "普通", "棕": "普通"}
ORDER = ["尼奥(416)", "闪光皮皮(164)", "尼尔(77)", "普通", "其他稀有", "没认出"]


def _path(inst: str, day: str) -> str:
    return os.path.join(accounts.LOGS_DIR, "fights", f"{inst}_{day}.jsonl")


def today() -> str:
    return f"{clock.nier_day():%m%d}"


def record(mode: str, mid, fight) -> None:
    """记一场。fight 是打完的 WildFight。"""
    now = clock.beijing_now()
    path = _path(instance(), today())
    os.makedirs(os.path.dirname(path), exist_ok=True)
    row = {"t": f"{now:%H:%M:%S}", "模式": mode, "图": mid, "敌方": fight.enemy, "打法": fight.plan,
           "结果": fight.outcome or "没打完", "胶囊": dict(fight.used)}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def night(inst: str, day: str) -> list:
    try:
        with open(_path(inst, day), encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
    except OSError:
        return []
    return [r for r in rows if r["模式"] == "nieo" and not 6 <= int(r["t"][:2]) < 20]


def summary(rows: list) -> dict:
    out = {}
    for r in rows:
        kind = CLASSES.get(r["敌方"], "其他稀有") if r["敌方"] else "没认出"
        c = out.setdefault(kind, {"遇到": 0, "抓到": 0, "其他": collections.Counter(), "胶囊": collections.Counter(), "每只橙": []})
        c["遇到"] += 1
        c["胶囊"].update(r["胶囊"])
        if r["结果"] == "抓到了":
            c["抓到"] += 1
            c["每只橙"].append(r["胶囊"].get("橙", 0))
        else:
            c["其他"][r["结果"]] += 1
    return {k: {**out[k], "其他": dict(out[k]["其他"]), "胶囊": dict(out[k]["胶囊"])} for k in ORDER if k in out}


def line(kind: str, c: dict) -> str:
    s = f"{kind}：遇到 {c['遇到']}、抓到 {c['抓到']}、其他 {c['其他']}、胶囊 {c['胶囊']}"
    n = c["每只橙"]
    return s + (f"、每只橙 平均 {sum(n) / len(n):.1f} 最少 {min(n)} 最多 {max(n)} 明细 {n}" if n else "")


def report(day: str = None, inst: str = None) -> str:
    """写出这一晚的统计，返回文字。没有记录返回空串。"""
    day, inst = day or today(), inst or instance()
    got = summary(night(inst, day))
    if not got:
        return ""
    text = "\n".join(line(k, c) for k, c in got.items())
    base = os.path.join(accounts.LOGS_DIR, f"nieo_stats_{inst}_{day}")
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(got, f, ensure_ascii=False, indent=1)
    with open(base + ".txt", "w", encoding="utf-8") as f:
        f.write(text + "\n")
    return text


if __name__ == "__main__":
    print(report(*sys.argv[1:3]) or "这一晚没有尼奥模式的记录")

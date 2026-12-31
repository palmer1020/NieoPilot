"""小号重配：在测试服用聊天指令，把精灵配成学习力推荐表里的性格、特性和学习力，100 级、个体 31。

命令行：python -m pilot.modes.alt_trainer look            只看：背包里每只要配成什么，不发指令
       python -m pilot.modes.alt_trainer bag             背包里推荐表有的都配一遍
       python -m pilot.modes.alt_trainer give 832 599    领这几只，配好放回仓库（背包要先清空）
真配之前先刷新登录。只在测试服用。登录的不是 2 号服就不发，免得指令发到正式服的聊天里。
退出码：0 = 全部配好，1 = 有没配好的，2 = 命令写错。

指令只改背包第一格，所以每只先设成首发。配完读面板核对，对不上再配一次。
"""
import json
import os
import sys
import time

from pilot.act import login
from pilot.base.config import DATA_DIR
from pilot.base.stop import Stopped, check_stop
from pilot.modes import shared as D
from pilot.modes.bag_two import put_back
from pilot.modes.ev_plan import SHEET, recommended
from pilot.see.natures import with_nature
from pilot.see.pet_panel import STATS, read_panel

with open(os.path.join(DATA_DIR, "alt_trainer.json"), encoding="utf-8") as _f:
    DATA = json.load(_f)

NATURE_ID = {name: i for i, name in enumerate(DATA["性格编号"])}
INFO_BOX = (620, 140, 980, 520)


def on_test_server() -> bool:
    if login._server_digit() == DATA["测试服"]:
        return True
    D.say("现在不是测试服，指令不发")
    return False


def send(command: str) -> None:
    """往聊天框发一条指令。"""
    if not on_test_server():
        raise RuntimeError("不是测试服")
    D.click(*DATA["聊天框"])
    time.sleep(0.3)
    D.type_text(command + "\r", clear=3)
    time.sleep(0.6)


def goal(pid: int):
    """推荐表里这只的 (性格, 特性, {项: 学习力})。没有这只返回 None。"""
    row = recommended(pid)
    if row is None:
        return None
    nature, ev = row
    tough = ev["hp"] + ev["def"] + ev["sdef"] > ev["atk"] + ev["satk"] + ev["sp"]
    return nature, SHEET[str(pid)][7] or DATA["没写特性时"]["防御" if tough else "进攻"], ev


def expected(plain: dict, nature: str, ev: dict) -> dict:
    """100 级时该有的能力值。plain 是平衡性格、学习力全 0 时的。每 4 点学习力加 1。"""
    return {s: with_nature(plain[s] * 4 + ev[s], nature, s) for s in STATS}


def read_first() -> dict:
    """背包第一格的信息栏。读完关背包，聊天框才点得到。"""
    if not (D.open_bag() and D.select_slot(1)):
        raise RuntimeError("背包第一格点不开")
    panel = read_panel(D.ui_stable(INFO_BOX))
    D.close_bag()
    return panel


def configure(pid: int) -> bool:
    """把第一格这只配成推荐的样子，读面板核对。"""
    nature, trait, ev = goal(pid)
    for command in ("/pet set lv 99", "/pet set dv 31", f"/pet set na {NATURE_ID['平衡']}", "/pev clear", "/pet set lv 100"):
        send(command)
    plain = read_first()
    if plain["id"] != pid or None in plain.values():
        D.save("trainer_unread")
        D.say(f"{pid} 清空后读不准：{plain}")
        return False
    for command in ("/pet set lv 99", f"/pet set na {NATURE_ID[nature]}", f"/pet set ab {DATA['特性编号'][trait]}",
                    *(f"/pev add {s} {n}" for s, n in ev.items() if n), "/pet set lv 100"):
        send(command)
    now = read_first()
    want = {"id": pid, "lv": 100, "dv": 31, **expected(plain, nature, ev), **{"ev_" + s: ev[s] for s in STATS}}
    wrong = {k: (now[k], v) for k, v in want.items() if now[k] != v}
    if wrong:
        D.save("trainer_wrong")
        D.say(f"{pid} 没配对（现在, 应该）：{wrong}")
        return False
    D.say(f"{pid} 配好：{nature} {trait}（特性没有核对）")
    return True


def bag_ids() -> list:
    """背包每格的序号，没认准的是 None。"""
    if not D.open_bag():
        raise RuntimeError("背包打不开")
    return [read_panel(D.ui_stable(INFO_BOX))["id"] if D.select_slot(slot) else None
            for slot, color in enumerate(D.slot_colors(), 1) if color]


def twice(pid: int) -> bool:
    return configure(pid) or configure(pid)


def do_bag() -> bool:
    """每次重新认一遍序号再设首发，因为设首发会换位置。"""
    todo, ok = bag_ids(), True
    for pid in todo:
        check_stop("小号重配")
        if pid is None or goal(pid) is None:
            D.say(f"跳过 {pid}：序号没认准，或者推荐表里没有")
            ok = False
            continue
        if todo.count(pid) > 1:
            D.say(f"跳过 {pid}：背包里不止一只，分不清哪只配过")
            ok = False
            continue
        ids = bag_ids()
        if pid not in ids or not D.set_first(ids.index(pid) + 1):
            ok = False
            continue
        ok = twice(pid) and ok
    return ok


def do_give(pids) -> bool:
    ok = True
    for pid in pids:
        check_stop("小号重配")
        if goal(pid) is None:
            D.say(f"推荐表里没有 {pid}，不领")
            ok = False
            continue
        if bag_ids():
            D.say("背包不是空的，先放回仓库再领")
            return False
        D.close_bag()
        send(f"/give pet {pid}")
        D.clear_dialogs(quiet=1.5)
        ok = twice(pid) and ok
        if not (D.open_bag() and put_back(1)):
            D.save("trainer_not_back")
            D.say(f"{pid} 没放回仓库，停")
            return False
    return ok


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd, rest = (argv or [""])[0], argv[1:]
    if not (cmd in ("look", "bag") and not rest or cmd == "give" and rest and all(x.isdigit() for x in rest)):
        print(__doc__)
        return 2
    try:
        if cmd == "look":
            for pid in bag_ids():
                D.say(pid, goal(pid) if pid else "序号没认准")
            return 0
        if not (on_test_server() and D.refresh_to_shield()):
            return 1
        return 0 if (do_bag() if cmd == "bag" else do_give([int(x) for x in rest])) else 1
    except (Stopped, RuntimeError) as e:
        D.say("停：", e)
        return 1


if __name__ == "__main__":
    D.run_main("alt_trainer")

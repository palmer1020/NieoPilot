"""刷性格：在实验室的基因重组器里吃闪光尼尔，直到性格是想要的那个。

命令行：python -m pilot.modes.gene_nature look 序号                 只看：读背包，打开重组器截图，不选也不重组
       python -m pilot.modes.gene_nature wash 序号 现在的性格 想要的性格 [--go] [--max 20]
不写 --go 只核对背包、说要做什么。写了才真的重组：先刷新登录，再一次吃掉 1 只闪光尼尔、花 5000 赛尔豆，收不回来。
退出码：0 = 刷到了（或只看完），1 = 没刷到，2 = 命令写错。

性格不认字：从「现在的性格」反推出不带性格的能力值，重组后再比，算出新性格（see/natures.py）。
所以「现在的性格」一定要写对，程序看不出写错。写错多半会算不出新性格而停下，也可能认成别的性格。
每次重组后，序号、等级、个体、学习力有一项变了就停。背包里的闪光尼尔用完，自己去仓库补。
"""
import json
import os
import sys
import time

import numpy as np

from pilot.base.config import DATA_DIR
from pilot.base.stop import Stopped, check_stop
from pilot.modes import shared as D
from pilot.modes.bag_two import take_pets
from pilot.modes.release import CONFIRM, TWO_KINDS
from pilot.see.colors import PET_COLORS, avatar_counts
from pilot.see.natures import NATURES, nature_of, raw_stats
from pilot.see.pet_panel import STATS, read_panel

with open(os.path.join(DATA_DIR, "gene_nature.json"), encoding="utf-8") as _f:
    DATA = json.load(_f)

SHINY = DATA["闪光尼尔"]
GEM_BITS = (16, 8, 4, 2, 1)
INFO_BOX = (620, 140, 980, 520)
SAME = ("id", "lv", "dv", *("ev_" + s for s in STATS))      # 重组前后不该变的


class Halt(Exception):
    """说清原因就停。"""


# ---------- 看 ----------

def gems(a) -> list:
    """选择精灵框里 6 格各自的个体值：每格 5 颗宝石，亮的加起来。空格是 0。"""
    g = DATA["个体宝石"]
    empty = np.array(g["空的颜色"])
    return [sum(bit for x, bit in zip(xs, GEM_BITS) if np.abs(a[y, x].astype(int) - empty).sum() >= 40)
            for y in g["行"] for xs in (g["左列"], g["右列"])]


def fur(a, xy):
    """(x, y) 这里的毛球是什么颜色。看不出返回 None。"""
    x, y = xy
    counts = avatar_counts(a, (x - 14, y - 14, x + 14, y + 14))
    name = max(counts, key=counts.get)
    return name if counts[name] >= 10 else None


def read_bag() -> list:
    """背包每格的信息栏，加上 "slot"。没认准的数字是 None。"""
    if not D.open_bag():
        raise Halt("背包打不开")
    out = []
    for slot, color in enumerate(D.slot_colors(), 1):
        if color and D.select_slot(slot):
            out.append({"slot": slot, **read_panel(D.ui_stable(INFO_BOX))})
    return out


def pick(bag: list, pid: int) -> dict:
    """要洗的那只。数字要全认准，而且背包里只有一只。"""
    mine = [p for p in bag if p["id"] == pid]
    if len(mine) != 1:
        raise Halt(f"背包里 {pid} 有 {len(mine)} 只，要正好 1 只：{[p['id'] for p in bag]}")
    if None in mine[0].values():
        D.save("gene_unread")
        raise Halt(f"{pid} 的数字没认全：{mine[0]}")
    return mine[0]


# ---------- 做 ----------

def open_machine() -> None:
    D.close_bag()
    if D.last_map() != DATA["实验室"] and not D.goto_planet("新地图.实验室", DATA["实验室"]):
        raise Halt("去不了实验室")
    before = D.grab()
    D.click(*DATA["重组器"])
    if D.wait_box_change(before, tuple(DATA["面板区"]), 8) is None:
        D.save("gene_no_panel")
        raise Halt("基因重组器没打开")


def choose(button: str, preview: str, pet: dict, bag: list) -> None:
    """点「选择精灵」，按个体和颜色选中这只。选择框的顺序和背包不一样，所以不能按格子选。"""
    want, color = sorted(p["dv"] for p in bag), PET_COLORS.get(pet["id"])
    if len({p["id"] for p in bag if p["dv"] == pet["dv"] and PET_COLORS.get(p["id"]) == color}) > 1:
        raise Halt(f"背包里有别的精灵和 {pet['id']} 颜色、个体都一样，分不清")
    D.click(*DATA[button], ui=True)
    a = D.wait(lambda b: sorted(g for g in gems(b) if g) == want, 8)
    if a is None:
        D.save("gene_chooser_mismatch")
        raise Halt(f"选择框里的个体 {gems(D.grab())} 和背包 {want} 对不上")
    spots = [xy for xy, g in zip(DATA["选择框格子"], gems(a)) if g == pet["dv"] and fur(a, xy) == color]
    if not spots:
        D.save("gene_not_in_chooser")
        raise Halt("选择框里找不到要的那只")
    D.click(spots[0][0] + DATA["格子名字右移"], spots[0][1] - 8, ui=True)
    time.sleep(0.3)
    D.click(*DATA["选择框确认"], ui=True)
    if D.wait(lambda b: gems(b) != gems(a) and fur(b, DATA[preview]) == color, 5) is None:
        D.save("gene_choose_fail")
        raise Halt("选完预览不对")


def recombine(pet: dict, bag: list) -> int:
    """重组一次，返回吃掉的那只闪光尼尔的个体。先吃个体低的。"""
    food = min((p for p in bag if p["id"] == SHINY), key=lambda p: p["dv"])
    open_machine()
    choose("选左边", "左预览", pet, bag)
    choose("选右边", "右预览", food, bag)
    check_stop("基因重组")
    D.click(*DATA["开始重组"], ui=True)
    a = D.wait(lambda b: D.dialog_kind(b) in TWO_KINDS, 5)
    if a is None:
        D.save("gene_no_cost")
        raise Halt("没弹出花 5000 赛尔豆的确认框")
    D.click(*CONFIRM[D.dialog_kind(a)])
    if D.wait(lambda b: D.dialog_kind(b) not in (None, *TWO_KINDS), 30) is None:
        D.save("gene_no_placed")
        raise Halt("30 秒没等到「已经放入了你的精灵背包」")
    D.click(*DATA["放入背包确认"], ui=True)
    D.clear_dialogs(quiet=0.8)
    return food["dv"]


def check(bag: list) -> None:
    if any(p["id"] is None or p["dv"] is None for p in bag):
        D.save("gene_unread")
        raise Halt(f"背包里有序号或个体没认准：{[(p['id'], p['dv']) for p in bag]}")


def wash(pid: int, now: str, target: str, go: bool = False, most: int = 20) -> bool:
    bag = read_bag()
    pet = pick(bag, pid)
    raw = raw_stats(pet, now)
    food = sum(p["id"] == SHINY for p in bag)
    D.say(f"{pid} 现在 {now}，想要 {target}，背包里闪光尼尔 {food} 只")
    if now == target or not go:
        D.say("已经是了" if now == target else "只看，没有重组。真要刷就加 --go")
        return True
    for n in range(1, most + 1):
        check_stop("刷性格")
        if not any(p["id"] == SHINY for p in bag):
            if not take_pets({SHINY}, 6 - len(bag)):
                D.say(f"闪光尼尔用完了，刷了 {n - 1} 次")
                return False
            bag = read_bag()
        check(bag)
        ate = recombine(pick(bag, pid), bag)
        bag = read_bag()
        new = pick(bag, pid)
        changed = {k: (pet[k], new[k]) for k in SAME if new[k] != pet[k]}
        if changed:
            D.save("gene_changed")
            raise Halt(f"重组后这些变了，不再刷：{changed}")
        got = nature_of(new, raw)
        D.say(f"第 {n} 次：{got or '没算出来'}（吃掉的闪光尼尔个体 {ate}）")
        if got == target:
            D.save("gene_done")
            return True
        if got is None:
            D.save("gene_unknown")
            raise Halt(f"算不出性格：{new}")
        raw = {s: raw[s] & more for s, more in raw_stats(new, got).items()}
    D.say(f"刷了 {most} 次还没刷到")
    return False


def look(pid: int) -> None:
    bag = read_bag()
    for p in bag:
        D.say(p)
    pick(bag, pid)
    open_machine()
    D.say("截图：", D.save("gene_look"))
    D.click(*DATA["关闭面板"], ui=True)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    go, most = "--go" in argv, 20
    try:
        if "--max" in argv:
            i = argv.index("--max")
            most = int(argv[i + 1])
            del argv[i:i + 2]
        argv = [x for x in argv if x != "--go"]
        cmd, pid, natures = argv[0], int(argv[1]), argv[2:]
        if (cmd, len(natures)) not in (("look", 0), ("wash", 2)) or not set(natures) <= set(NATURES):
            raise ValueError(argv)
    except (ValueError, IndexError):
        print(__doc__)
        return 2
    try:
        if cmd == "look":
            look(pid)
            return 0
        if go and natures[0] != natures[1] and not D.own_team_start():
            return 1
        return 0 if wash(pid, *natures, go=go, most=most) else 1
    except (Stopped, Halt) as e:
        D.say("停：", e)
        return 1


if __name__ == "__main__":
    D.run_main("gene_nature")

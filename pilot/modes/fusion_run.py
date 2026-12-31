"""融合：实验室的精灵融合转生仓，主精灵加副精灵，出一颗元神珠。成功后两只都没了，每炉 1000 赛尔豆。

命令行：python -m pilot.modes.fusion_run look 西格            只看：数仓库里的材料，打开转生仓截图，不放精灵
       python -m pilot.modes.fusion_run run 西格 [几对] --go  真的融，默认 3 对，最多 3 对
       python -m pilot.modes.fusion_run room 西格            每组特性还能出几颗粉珠
       python -m pilot.modes.fusion_run have 西格 奇异 2      记下这种特性已经有几只
       python -m pilot.modes.fusion_run hatched 西格 奇异     孵出来一只：已有加一，没孵的减一
       python -m pilot.modes.fusion_run pink                 去露希欧星给粉珠吸能，一颗吸三次
配方是「西格」或「卡鲁」。不写 --go 不融；大号还要 fusion.json 的「大号可以融合」改成 true。

一轮：背包二清空 → 取主精灵，喂经验到高级形态（只有大号有超能 NoNo，小号直接取高级形态）→ 取副精灵 → 恢复
→ 一对对融，失败的同一对再融一次 → 剩下的放回仓库，大号把背包二取回来。
换组规则（用户 12-26）：珠子不孵开不知道特性，所以一组缺几种就最多出几颗粉珠，最多 4 颗，满了换下一组。
"""
import os
import sys
import time

from pilot.base.config import LOGS_DIR
from pilot.base.stop import Stopped, check_stop, instance
from pilot.base.store import read_json, write_json
from pilot.modes import base_home, release
from pilot.modes import fusion_level as F
from pilot.modes import shared as D
from pilot.modes import timers as T
from pilot.modes.bag_two import take_pets
from pilot.see.colors import PET_COLORS, avatar_counts
from pilot.see.dialogs import TWO_KINDS, two_xy

RECIPES, GROUPS, POD = F.FUSION["配方"], F.FUSION["特性组"], F.FUSION["转生仓"]
TRAITS = F.FUSION["特性清单"]
MAX_PAIRS = 3
SCREEN = (0, 0, 1200, 700)


# ---------- 记账 ----------

def _state_file() -> str:
    return os.path.join(LOGS_DIR, f"fusion_{instance()}.json")


def load_state(recipe: str) -> dict:
    """{"已有": {特性: 只数}, "没孵": {组: 粉珠数}}"""
    return {"已有": {}, "没孵": {}, **read_json(_state_file()).get(recipe, {})}


def save_state(recipe: str, st: dict) -> None:
    write_json(_state_file(), {**read_json(_state_file()), recipe: st})


def group_of(trait: str) -> str:
    return next(g for g, traits in GROUPS.items() if trait in traits)


def room(recipe: str, st: dict) -> dict:
    """每组还能出几颗粉珠。"""
    two = RECIPES[recipe]["两只的特性"]
    out = {}
    for g, traits in GROUPS.items():
        lack = sum(max(0, (2 if t in two else 1) - st["已有"].get(t, 0)) for t in traits)
        out[g] = max(0, min(lack, F.FUSION["一组最多几颗粉珠"]) - st["没孵"].get(g, 0))
    return out


def next_trait(recipe: str, st: dict):
    """下一炉选什么特性：先是要两只的那几种所在的组，再按组的顺序。都满了返回 None。"""
    left = room(recipe, st)
    for g in [group_of(t) for t in RECIPES[recipe]["两只的特性"]] + list(GROUPS):
        if left[g]:
            two = RECIPES[recipe]["两只的特性"]
            return min(GROUPS[g], key=lambda t: st["已有"].get(t, 0) - (2 if t in two else 1))
    return None


def book_pink(recipe: str, trait: str) -> None:
    st, g = load_state(recipe), group_of(trait)
    st["没孵"][g] = st["没孵"].get(g, 0) + 1
    save_state(recipe, st)
    T.pink_pending_add(1, f"{recipe} {trait}")


# ---------- 看画面 ----------

def color_at(a, x: int, y: int, r: int = 14):
    counts = avatar_counts(a, (x - r, y - r, x + r, y + r))
    name = max(counts, key=counts.get)
    return name if counts[name] >= 20 else None


def list_colors(a) -> list:
    """右边「选择你要融合的精灵」6 格的毛球颜色。选不了的是灰卡，认不出颜色。"""
    dx, dy = POD["毛球偏移"]
    return [color_at(a, x + dx, y + dy) for x, y in POD["列表格子"]]


def cell_selected(a, i: int) -> bool:
    """这一格的上边框变成白色或黄色。"""
    x, y = POD["列表格子"][i]
    row = a[y - 27:y - 24, x - 50:x + 70].astype(int)
    lit = (row[..., 0] > 200) & (row[..., 1] > 180) & ((row[..., 2] < 120) | (row[..., 2] > 225))
    return int(lit.any(0).sum()) >= 40


def white_box(a) -> bool:
    """中间有白底的提示框。"""
    return float((a[300:380, 450:750].min(2) > 235).mean()) > 0.8


def result_up(a) -> bool:
    """融合的结果框：里面有珠子图，白底没有普通提示框那么满；正中一个蓝确认。动画的白光也会变白，所以要看按钮。"""
    p = a[436:450, 575:625].astype(int)
    white = float((a[300:380, 450:750].min(2) > 235).mean())
    return white > 0.45 and float(((p[..., 2] > 150) & (p[..., 0] < 120)).mean()) > 0.2


def bead(a):
    """结果框里珠子那块有颜色的像素。"""
    x0, y0, x1, y1 = POD["珠子区"]
    p = a[y0:y1, x0:x1].reshape(-1, 3).astype(int)
    return p[p.max(1) - p.min(1) > 80], len(p)


def read_result(a):
    """结果："粉珠" / "珠子" / "失败"；认不出返回 None。

    成功：左边有彩色珠子，右边有黄色头盔图。失败：中间有一行红字，没有珠子。
    """
    lit, n = bead(a)
    hat = a[280:360, 665:745].astype(int)
    if len(lit) / n > 0.12 and ((hat[..., 0] > 200) & (hat[..., 1] > 140) & (hat[..., 2] < 90)).mean() > 0.08:
        r, _g, b = lit.mean(0)
        return "粉珠" if r > b else "珠子"          # 紫珠蓝多，粉珠红多
    red = a[340:362, 540:600].astype(int)
    if len(lit) / n < 0.03 and ((red[..., 0] > 190) & (red[..., 1] < 90) & (red[..., 2] < 90)).mean() > 0.03:
        return "失败"
    return None


# ---------- 转生仓 ----------

def close_pod() -> None:
    """特性清单开着时面板会往右移，所以两个位置的 X 都点一下。"""
    for xy in POD["关闭"]:
        D.click(*xy)
        time.sleep(0.5)


def open_pod() -> bool:
    if not D.goto_planet("新地图.实验室", POD["实验室"]):
        return False
    before = D.ui_stable(SCREEN, to=3)
    for _ in range(10):
        check_stop("开转生仓")
        D.click(*POD["入口"])
        if D.diff(D.ui_stable(SCREEN, to=2), before, SCREEN) > 15:
            return True
    D.save("fuse_no_pod")
    D.say("转生仓没打开")
    return False


def pick_slot(which: str, color: str) -> bool:
    """主格或副格放上 color 颜色的精灵。"""
    x, y = POD[which]
    if which == "副格":                       # 不先关掉主格的列表，里面还是主精灵那一份，副精灵是灰卡
        D.click(*POD["列表关闭"])
        D.wait(lambda a: not any(list_colors(a)), 2.5)
    D.click(x, y)
    last, end = None, time.time() + 10
    while time.time() < end:                  # 列表先出空格子，毛球后加载：两次读到一样才算
        check_stop("选融合精灵")
        cols = list_colors(D.grab())
        if color in cols and cols == last:
            break
        last = cols
        time.sleep(0.4)
    else:
        D.save("fuse_not_in_list")
        D.say(f"{which}：列表里没有{color}，读到 {last}")
        return False
    i = cols.index(color)
    for _ in range(6):                        # 列表刚出来的一两秒不吃点击
        D.click(*POD["列表格子"][i])
        if D.wait(lambda a: cell_selected(a, i), 1.5) is not None:
            break
    else:
        D.save("fuse_no_frame")
        D.say(f"{which}：点了没选中")
        return False
    D.click(*POD["列表确认"])
    if D.wait(lambda a: color_at(a, x, y + 5, 20) == color, 4) is None:
        D.save("fuse_slot_empty")
        D.say(f"{which}：确认后格子里不是{color}")
        return False
    return True


def fuse_once(recipe: str, trait: str):
    """融一炉。返回 "粉珠" / "珠子" / "失败" / "缺材料"；中途不对返回 None。"""
    main, sub = (PET_COLORS[RECIPES[recipe][k]["序号"]] for k in ("主", "副"))
    if not (pick_slot("主格", main) and pick_slot("副格", sub)):
        return None
    a = D.grab()
    if [color_at(a, POD[k][0], POD[k][1] + 5, 20) for k in ("主格", "副格")] != [main, sub]:
        D.save("fuse_slots_wrong", a)
        D.say("两格的颜色不是一主一副，不融")
        return None
    D.click(*POD["特性清单"])
    before = D.ui_stable(SCREEN, to=2)
    i = TRAITS.index(trait)
    D.click(POD["特性列x"][i % 4], int(POD["特性首行y"] + POD["特性行距"] * (i // 4)))
    a = D.ui_stable(SCREEN, to=2.5)
    if D.diff(a, before, SCREEN) < 0.5:
        D.save("fuse_trait")
        D.say(f"点「{trait}」画面没变")
        return None
    check_stop("融合")
    D.click(*POD["融合"])
    a = D.wait(lambda q: white_box(q) and D.dialog_kind(q) is not None, 6)
    if a is None:
        D.save("fuse_no_cost")
        D.say("没出 1000 赛尔豆的确认框")
        return None
    kind = D.dialog_kind(a)
    if kind not in TWO_KINDS:                 # 只有一个按钮：材料不足，不花豆
        D.save("fuse_no_material", a)
        D.click(*POD["结果确认"])
        D.say(f"「{trait}」的材料不够")
        return "缺材料"
    D.click(*two_xy(kind))
    if D.wait(lambda q: D.dialog_kind(q) not in TWO_KINDS, 4) is None:
        D.save("fuse_cost_stuck")
        return None
    if D.wait(result_up, 40) is None:
        D.save("fuse_no_result")
        D.say("40 秒没等到结果")
        return None
    a = D.ui_stable((450, 280, 750, 460), to=3)
    got = read_result(a)
    D.save(f"fuse_{got}", a)
    if got is None:
        D.say("结果框认不出")
        return None
    if got == "粉珠":
        book_pink(recipe, trait)
    D.click(*POD["结果确认"])
    D.wait(lambda q: not result_up(q), 4)
    return got


# ---------- 一整轮 ----------

def really(go: bool) -> bool:
    if go and instance() == "main" and F.FUSION["大号可以融合"] is not True:
        D.say("大号的融合关着：只看不融")
        return False
    return go


def feed_main(recipe: str, slots) -> bool:
    """背包这几格是最低形态，喂到高级形态。"""
    top = RECIPES[recipe]["主"]["序号"]
    low, mid, big, more = RECIPES[recipe]["喂"]
    if not F.open_alloc():
        return False
    for slot in slots:
        if not F.feed_slot(slot, big, low):
            return False
        for _ in range(3):
            if not F.pid_is(F.alloc_pid(), mid):
                break
            if not F.feed_slot(slot, more, mid):
                return False
        if not F.pid_is(F.alloc_pid(), top):
            D.save("fuse_fed_wrong")
            D.say(f"第 {slot} 格喂完是 {F.alloc_pid()} 号，不是 {top}")
            return False
    return F.close_alloc()


def fill_bag(recipe: str, n: int) -> int:
    """背包二清空后放 n 主 n 副，返回配成了几对。"""
    main, sub = RECIPES[recipe]["主"], RECIPES[recipe]["副"]
    if not (D.bag2_open() and D.bag2_empty_all()):
        return 0
    got = take_pets({main["序号"]}, n, main["系"])          # 上次喂好没融掉的先用
    if got < n and instance() == "main":
        more = take_pets({RECIPES[recipe]["喂"][0]}, n - got, main["系"])
        if more and not feed_main(recipe, range(got + 1, got + more + 1)):
            F.close_alloc()
            return 0
        got += more
    if not got or not D.bag2_open():
        D.say(f"主精灵取到 {got} 只")
        return 0
    pairs = take_pets({sub["序号"]}, got, sub["系"])
    want = sorted([PET_COLORS[main["序号"]]] * got + [PET_COLORS[sub["序号"]]] * pairs)
    if sorted(c for c in D.slot_colors() if c) != want:
        D.save("fuse_bag_wrong")
        D.say(f"背包二不是刚放进去的那几只：{D.slot_colors()}")
        return 0
    D.say(f"主 {got} 只，副 {pairs} 只")
    return pairs if pairs and D.heal_page1(check_page=False) else 0       # 1 滴血的在列表里选不了


def restore() -> bool:
    """剩下的放回仓库；大号把背包二的 6 只取回来，再切回背包一。跟随开局设过，不再点。"""
    if instance() == "main":
        ok = D.reset_bag2()
        return D.prep_pets(bag=1) and ok
    ok = D.bag2_open() and D.bag2_empty_all()
    return D.close_bag() and ok


def run(recipe: str, pairs: int = MAX_PAIRS, go: bool = False) -> bool:
    """一轮。返回有没有顺利走完。"""
    st = load_state(recipe)
    D.say(f"{recipe}：下一炉选 {next_trait(recipe, st)}，{pairs} 对")
    if not really(go):
        D.say("只看，没有融。真要融就加 --go")
        return True
    if next_trait(recipe, st) is None:
        D.say("每组的粉珠都够了，先孵开看特性")
        return True
    if not D.mode_start():
        return False
    results = []
    try:
        for _ in range(fill_bag(recipe, pairs)):
            trait = next_trait(recipe, load_state(recipe))
            if trait is None:
                return True
            for _try in range(2):               # 失败两只都还在，再融一次
                check_stop("融合")
                close_pod()
                if not open_pod():
                    return False
                got = fuse_once(recipe, trait)
                results.append((trait, got))
                if got != "失败":
                    break
            if got in (None, "缺材料"):
                return False
        return bool(results)
    finally:
        D.say("结果：", results)
        _cleanup()


def _cleanup() -> None:
    """不管停在哪都收拾好：费用框点取消，结果框点确认，关转生仓，还原背包。"""
    if not D.back_online(lead=None, follow=None):
        D.say("回到了登录页，又登不上，背包没还原")
        return
    kind = D.dialog_kind(D.grab())
    if kind in TWO_KINDS:
        D.click(*two_xy(kind, confirm=False))
        time.sleep(1)
    D.clear_dialogs(quiet=0.8)
    close_pod()
    if not restore():
        D.save("fuse_not_restored")
        D.say("背包没还原好")


def look(recipe: str) -> bool:
    cfg = RECIPES[recipe]
    for cat, ids in ((cfg["主"]["系"], [cfg["主"]["序号"], cfg["喂"][0]]), (cfg["副"]["系"], [cfg["副"]["序号"]])):
        for pid in ids:
            got = release.count_ids(cat, [pid], PET_COLORS[pid])
            D.say(f"{cat} {pid}：{got[0][pid] if got else '没数成'}")
    if not (D.close_storage() and D.close_bag() and open_pod()):
        return False
    D.say("截图：", D.save("fuse_look"))
    close_pod()
    return True


def absorb_pink() -> int:
    """给没吸满的粉珠吸能。一颗吸三次，每次吸完要离开这张图再回来（用户 12-26）。返回吸满几颗。"""
    done = 0
    where = base_home.DATA["复形"]["粉珠"]
    while T.pink_pending() > 0:
        for _ in range(5):                      # 没吸满时弹的是别的框，a_ys_absorb 算没吸到；多留两次余量
            check_stop("粉珠吸能")
            if D.last_map() == where["地图"] and not base_home.a_base():
                return done
            if base_home.a_ys_absorb(1, bead="粉珠"):
                break
        else:
            return done
        T.pink_pending_add(-1, "吸满能")
        T.pink_add(1, "吸满能")
        done += 1
    return done


# ---------- 命令行 ----------

def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    go = "--go" in argv
    argv = [x for x in argv if x != "--go"]
    cmd, recipe, rest = (argv + ["", ""])[0], (argv + ["", ""])[1], argv[2:]
    known = recipe in RECIPES
    ok = {"look": known and not rest, "room": known and not rest, "pink": len(argv) == 1,
          "run": known and (not rest or len(rest) == 1 and rest[0] in ("1", "2", "3")),
          "have": known and len(rest) == 2 and rest[0] in TRAITS and rest[1].isdigit(),
          "hatched": known and len(rest) == 1 and any(rest[0] in g for g in GROUPS.values())}.get(cmd)
    if not ok:
        print(__doc__)
        return 2
    try:
        if cmd == "look":
            return 0 if look(recipe) else 1
        if cmd == "run":
            return 0 if run(recipe, int(rest[0]) if rest else MAX_PAIRS, go) else 1
        if cmd == "pink":
            if T.pink_pending() and not D.mode_start():
                return 1
            D.say(f"吸满 {absorb_pink()} 颗，还有 {T.pink_pending()} 颗")
            return 0 if T.pink_pending() == 0 else 1
        st = load_state(recipe)
        if cmd == "have":
            st["已有"][rest[0]] = int(rest[1])
        elif cmd == "hatched":
            g = group_of(rest[0])
            st["已有"][rest[0]] = st["已有"].get(rest[0], 0) + 1
            st["没孵"][g] = max(0, st["没孵"].get(g, 0) - 1)
        if cmd != "room":
            save_state(recipe, st)
        D.say({g: n for g, n in room(recipe, st).items() if n}, "下一炉选", next_trait(recipe, st))
        return 0
    except Stopped as e:
        D.say("停：", e)
        return 1


if __name__ == "__main__":
    D.run_main("fusion_run")

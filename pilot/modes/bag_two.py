"""从仓库取精灵进背包、把精灵放回仓库。认精灵看序号，不看颜色，因为仓库里有同色的。"""
import time

from pilot.act.bag import PET_COLOR
from pilot.base.stop import check_stop, instance
from pilot.modes import release
from pilot.modes import shared as D
from pilot.see.colors import PET_COLORS

TEAM1, TEAM = tuple(release.DATA["背包一"]), tuple(release.DATA["背包二"])
ELITE_TAB, ALL = (690, 120), (388, 535)
PUT_IN_BAG = (590, 580)


def _find(pid: int, hint):
    """pid 在精英仓库第几格。先看记下的那格；取走一只后仓库会重新排，不对就从头找。"""
    if hint is not None and release.cell_id(hint) == pid:
        return hint
    colors = release.cell_colors(D.grab())
    for k in range(28):
        if colors[k] is not None and release.cell_id(k) == pid:
            return k
    return None


def _take(pid: int, k) -> bool:
    if k is None:
        D.save("bag2_pet_missing")
        D.say(f"精英仓库里没有 {pid}")
        return False
    D.click(*PUT_IN_BAG)
    if D.wait(D.dlg, 3.0) is None:
        D.save("bag2_put_nodlg")
        D.say(f"{pid} 放入背包没出提示")
        return False
    D.clear_dialogs(quiet=0.4)
    return True


def take_team(team) -> bool:
    """按 team 的顺序从精英仓库取进背包，先取的在前格。背包开着、空格够用时调用。取完关仓库，背包留着开。"""
    if not release.open_storage():
        return False
    D.click(*ELITE_TAB)
    time.sleep(1.2)
    D.click(*ALL)
    time.sleep(1.2)
    seen = {}
    for k, color in enumerate(release.cell_colors(D.grab())):
        if color is not None and len(seen) < len(team):
            pid = release.cell_id(k)
            if pid in team:
                seen[pid] = k
    ok = True
    for pid in team:
        k = _find(pid, seen.get(pid))
        if not _take(pid, k):
            ok = False
            continue
        seen = {p: q - (q > k) for p, q in seen.items()}        # 取走一只，后面的往前挪一格
    return D.close_storage() and ok


def take_pets(ids, n: int, cat: str = "全部精灵", check=None, max_pages: int = release.MAX_PAGES) -> int:
    """从普通仓库取 n 只序号在 ids 里的进现在这个背包（要有空位），返回取了几只。取完关仓库，背包留着开。

    先按颜色挑格子再点开读序号。同一页从后往前取，前面的格子不会挪位。check()：选中以后额外的核对，返回 False 就跳过这只。
    """
    colors, got = {PET_COLORS.get(i) for i in ids}, 0
    if not release.open_cat(cat):
        return 0
    for _ in range(max_pages):
        check_stop("仓库取精灵")
        cols = release.stable_colors()
        if not cols:
            break
        for k in [k for k in range(27, -1, -1) if cols[k] in colors]:
            if got < n and release.cell_id(k) in ids and (check is None or check()):
                if not _take(ids, k):
                    D.close_storage()
                    return got
                got += 1
        if got >= n or None in cols or not release.page_click(release.XY["下一页"]):
            break
    D.close_storage()
    return got


def put_back(slot: int) -> bool:
    """背包开着，把这一格放回仓库。后面的会往前挪一格。"""
    before = [c for c in D.slot_colors() if c]
    if not D.select_slot(slot):
        return False
    D.ck("精灵背包.放回仓库")
    return D.wait(lambda a: len([c for c in D.slot_colors(a) if c]) == len(before) - 1, 3) is not None


def restore_bag2() -> bool:
    """把背包二原来的 6 只取回来。"""
    return take_team(TEAM)


def reset_bag2() -> bool:
    """清空背包二，再把原来的 6 只取回来。先确认开着的是背包二，免得清了背包一。取完背包留着开。"""
    return D.bag2_open() and D.bag2_empty_all() and D.restore_bag2()


def refill_bag1() -> bool:
    """把背包一缺的那只从精英仓库补回来，不清空。没有空格时，先把不属于背包一的放回仓库。

    有两只同色时分不清哪只是自己的，不动，返回 False。取完背包留着开。
    """
    if not (D.open_bag() and D.bag_to(1)):
        return False
    colors = D.slot_colors()
    if any(c and colors.count(c) > 1 for c in colors):
        D.say(f"背包一有同色的 {colors}，分不清，不动")
        return False
    ours = [PET_COLORS[p] for p in TEAM1]
    missing = [p for p, c in zip(TEAM1, ours) if c not in colors]
    if not missing:
        return False
    extra = [k for k, c in enumerate(colors, 1) if c and c not in ours]
    room = colors.count(None)
    for slot in reversed(extra):
        if room >= len(missing):
            break
        if not put_back(slot):
            return False
        room += 1
    D.say(f"背包一缺 {missing}，从精英仓库补")
    return take_team(missing)


def own_team_start() -> bool:
    """背包一放着要练的精灵时的开局：刷新登录，再让鱼龙王（小号是亨姆）跟随。

    和 mode_start 的差别：不核对那 6 只，不动首发；要跟随的不在背包里就不跟。
    """
    if not D.reconnect(lead=None, follow=None):
        return False
    pet = {"main": "鱼龙王", "alt": "亨姆"}.get(instance())
    if pet is None:
        return True
    if not (D.open_bag() and D.bag_to(1)):
        return False
    if D.slot_colors().count(PET_COLOR[pet]) != 1:
        D.say(f"{pet} 不在背包里，不设跟随")
        return D.close_bag()
    return D.follow(pet, 1)

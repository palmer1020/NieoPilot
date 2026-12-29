"""从精英仓库把一队精灵取进背包二。认精灵看序号，不看颜色，因为仓库里有同色的。"""
import time

from pilot.modes import release
from pilot.modes import shared as D

TEAM = tuple(release.DATA["背包二"])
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
    """按 team 的顺序从精英仓库取进背包，先取的在前格。要在背包二开着、6 格都空时调用。取完关仓库，背包留着开。"""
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


def restore_bag2() -> bool:
    """把背包二原来的 6 只取回来。"""
    return take_team(TEAM)

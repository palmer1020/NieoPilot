"""放生：在精灵仓库里按系放掉不要的精灵。放生不可逆，所以默认只看不点（dry=True）。

命令行（永远不点放生）：python -m pilot.modes.release look 超能系|机械系|暗影系|依卢
真放要同时满足：代码里写了 dry=False；没设环境变量 NIEO_NO_RELEASE=1；
不是大号，或 release.json 的「大号可以放生」改成了 true（用户定：放生先只用小号测）。

每只放生前：颜色对、序号连读两次一致且在允许名单、不是我方精灵、选中框还在这一格。
放完：格子必须正好少掉这一只。任何一项对不上就截图、整个停下。
"""
import json
import os
import sys
import time

import numpy as np

from pilot.base.config import DATA_DIR
from pilot.base.stop import check_stop, instance
from pilot.modes import shared as D
from pilot.see.colors import PAL

with open(os.path.join(DATA_DIR, "release.json"), encoding="utf-8") as _f:
    DATA = json.load(_f)

PLAN = DATA["放生计划"]
KEEP = frozenset(DATA["绝不放生"])
XY = DATA["坐标"]
CONFIRM, CANCEL = DATA["放生确认框"], DATA["放生取消框"]
TWO_KINDS = ("two", "two2", "two_low")
MAX_PAGES = 60

# 最近一次跑批中途停下的原因；None = 正常走完
LAST = {"problem": None}


def release_off(release=None) -> bool:
    """这次不许放生：参数 release=False、环境变量 NIEO_NO_RELEASE=1，或者是大号而 release.json 里还没准许。"""
    return (release is False or os.environ.get("NIEO_NO_RELEASE", "").strip() not in ("", "0")
            or (instance() == "main" and DATA["大号可以放生"] is not True))


def really(dry: bool) -> bool:
    """这次是不是真放。"""
    if dry is False and release_off():
        D.say("放生关着：只看不放")
        return False
    return dry is False


def _problem(why: str, tag: str, a=None) -> None:
    LAST["problem"] = why
    D.save(tag, D.grab() if a is None else a)
    D.say(f"放生停下：{why}")


# ---------- 看画面 ----------

def cell(k: int) -> tuple:
    """第 k 格（0–27）的中心。"""
    x, y = XY["第1格"]
    return x + XY["格距"] * (k % 7), y + XY["格距"] * (k // 7)


def cell_colors(a) -> list:
    """28 格各是什么颜色；空格是 None。"""
    out = []
    for k in range(28):
        x, y = cell(k)
        c = a[y - 22:y + 22, x - 25:x + 25].reshape(-1, 3).astype(int)
        cnt = {n: int((np.abs(c - np.array(v)).sum(1) <= 12).sum()) for n, v in PAL.items()}
        n, m = max(cnt.items(), key=lambda t: t[1])
        out.append(n if m >= 25 else None)
    return out


def display_ready(a=None) -> bool:
    """「展示」两个白字在 = 这一页加载完。字会左右挪几像素，所以数白点。"""
    a = D.grab() if a is None else a
    x0, y0, x1, y1 = XY["展示字区"]
    r = a[y0:y1, x0:x1].reshape(-1, 3)
    return int((r.min(1) > 220).sum()) >= 40


def selected(a, k: int) -> bool:
    """第 k 格上沿有选中的黄框。"""
    x, y = cell(k)
    p = a[y - 33:y - 30, x - 20:x + 20].reshape(-1, 3).astype(int)
    return int(((p[:, 0] > 200) & (p[:, 1] > 200) & (p[:, 2] < 120)).sum()) >= 10


def stable_colors(to: float = 4.0):
    """等加载完再读 28 格，连续两帧一样才算，一直不稳返回 None。最后一格是空的时多等到 2 秒，免得把没加载完当成最后一页。"""
    D.wait(display_ready, 5)
    t0, last = time.time(), None
    while time.time() - t0 < to:
        check_stop("放生读格子")
        c = cell_colors(D.grab())
        if c == last and (c[27] is not None or time.time() - t0 >= 2.0):
            return c
        last = c
        time.sleep(0.3)
    return None


def read_id(a=None):
    """信息栏里的序号；读不出返回 None。"""
    v = D.read_digits(D.grab() if a is None else a, tuple(XY["序号区"]))
    return int(v) if v is not None and str(v).isdigit() else None


def read_got_date(a=None):
    """信息栏里的获得时间，如 20261224；凑不出合理的 8 位日期返回 None。"""
    raw = D.read_digits(D.grab() if a is None else a, tuple(XY["获得时间区"]), raw=True)
    s = "".join(c for c in str(raw or "") if c.isdigit())
    try:
        time.strptime(s, "%Y%m%d")
    except ValueError:
        return None
    return s if len(s) == 8 else None


def read_twice(read):
    """连读两次一致才算，否则 None。"""
    first = read()
    time.sleep(0.25)
    return first if first is not None and first == read() else None


# ---------- 翻页、开关仓库 ----------

def page_click(xy) -> bool:
    """翻一页：「展示」先变暗（加载中）再变亮才算翻好。最后一页点了不会变暗，返回 False。"""
    D.click(*xy)
    dark = D.wait(lambda a: not display_ready(a), 1.5) is not None
    ok = D.wait(display_ready, 6) is not None
    return dark and ok


def cur_page(a=None) -> tuple:
    """(当前页, 总页)；读不出是 (None, None)。只用来写日志，不拿来做判断。"""
    s = D.read_digits(D.grab() if a is None else a, tuple(XY["页码区"]), raw=True) or ""
    try:
        p, t = str(s).split("/")
        return int(p), int(t)
    except ValueError:
        return None, None


def goto_page(page: int) -> bool:
    """回第一页再往后翻到第 page 页。放完一页最后一只时，仓库会自己跳到别的页。"""
    if not D.sto_first_page():
        return False
    for _ in range(page - 1):
        check_stop("放生翻页")
        if not page_click(XY["下一页"]):
            return False
    return True


def open_storage() -> bool:
    """开背包 → 精灵仓库。背包留着开。"""
    if D.storage_open():
        return True
    if not D.ensure_bag(1):
        D.save("rel_no_bag")
        return False
    time.sleep(0.5)
    D.click(*XY["仓库图标"])
    if D.wait(D.storage_open, 6) is None:
        D.save("rel_no_storage")
        D.say("仓库没打开")
        return False
    return True


def open_cat(cat: str) -> bool:
    """仓库 → 精灵仓库页签 → 点系 → 第一页。"""
    if not open_storage():
        return False
    D.click(*XY["精灵仓库页签"])
    time.sleep(0.8)
    D.ck(f"新精灵仓库.{cat}")
    time.sleep(1.5)
    ok = D.sto_first_page()
    time.sleep(0.8)
    return bool(ok)


def cell_id(k: int):
    """点格子直到出黄框、等「展示」亮，再读序号（连读两次一致）。失败返回 None。只选中，不放生。"""
    for _ in range(6):
        check_stop("放生选格子")
        D.click(*cell(k))
        if D.wait(lambda a: selected(a, k), 1.0) is not None:
            break
    else:
        D.save("rel_no_yellow")
        D.say(f"格 {k + 1} 点不出黄框")
        return None
    if D.wait(display_ready, 5) is None:
        D.save("rel_show_dark")
        D.say("「展示」一直没亮")
        return None
    time.sleep(0.3)
    return read_twice(read_id)


# ---------- 放一只 ----------

def cancel_dialog() -> None:
    """放生没按预期走：左右框还在就点取消，别让后面的清框顺手点了确认。"""
    kind = D.dialog_kind(D.grab())
    if kind in TWO_KINDS:
        D.click(*CANCEL[kind])
        D.wait(lambda q: D.dialog_kind(q) not in TWO_KINDS, 2.0)


def confirm_release(grid_ok) -> bool:
    """点了「放生」以后：左右框点确认 → 「已回归野外」单按钮框点确认 → 框没了、格子露出来。

    grid_ok(a) 判断格子露出来了。先后出现别的框，或者 12 秒没走完，都算失败。
    """
    a = D.wait(lambda q: D.dialog_kind(q) is not None, 3.0)
    if a is None:
        D.save("rel_no_dialog")
        return False
    kind = D.dialog_kind(a)
    if kind not in TWO_KINDS:
        D.save("rel_unexpected_first_dialog", a)
        return False
    D.click(*CONFIRM[kind])
    if D.wait(lambda q: D.dialog_kind(q) not in TWO_KINDS, 2.0) is None:
        D.save("rel_confirm_not_closed")
        return False
    got_ok, end = False, time.time() + 12
    while time.time() < end:
        check_stop("放生确认")
        a = D.grab()
        kind = D.dialog_kind(a)
        if kind == "one":
            D.click(*CONFIRM["one"])
            got_ok = True
            D.wait(lambda q: D.dialog_kind(q) != "one", 1.5)
        elif kind is not None:
            D.save("rel_unexpected_dialog", a)
            return False
        elif got_ok and grid_ok(a):
            return True
        time.sleep(0.1)
    D.save("rel_confirm_timeout")
    return False


def release_one(k: int, ids, color: str, dry: bool = True, extra=None) -> bool:
    """核对第 k 格，全对上才放生。dry=True 时核对完就返回，不点放生。

    extra()：额外的核对（依卢用它查获得时间），不通过返回 False。
    返回 True = 核对通过（真放时：并且放生确认走完）。
    """
    allowed = set(ids) - KEEP
    if D.dialog_kind(D.grab()) is not None:
        _problem("放生前屏幕上有框", "rel_dialog_before")
        return False
    if cell_colors(D.grab())[k] != color:
        _problem(f"格 {k + 1} 颜色不是 {color}", "rel_wrong_color")
        return False
    pid = cell_id(k)
    if pid is None or pid not in allowed:
        _problem(f"格 {k + 1} 序号 {pid} 不在允许名单 {sorted(allowed)}", f"rel_skip_{pid}")
        return False
    if extra is not None and not extra():
        _problem(f"格 {k + 1}（序号 {pid}）额外核对没过", f"rel_extra_{pid}")
        return False
    if not really(dry):
        D.say(f"[只看] 会放生：格 {k + 1} 序号 {pid} 颜色 {color}")
        return True
    a = D.grab()
    if not selected(a, k) or not D.storage_open(a) or cell_colors(a)[k] != color:
        _problem(f"点放生前画面变了（格 {k + 1}）", "rel_changed", a)
        return False
    D.ck("新精灵仓库.放生")
    ok = confirm_release(lambda q: bool(D.storage_open(q)) and display_ready(q))
    D.say(f"放生 格 {k + 1} 序号 {pid}：{'完成' if ok else '没走完，停'}")
    if not ok:
        LAST["problem"] = "放生确认没走完"
        cancel_dialog()
    return ok


# ---------- 放一个系 ----------

def stop_index(cols: list, rule: str, stop, read=None) -> int:
    """这一页从第几格起不能再碰；28 = 整页都可以。读不出序号时从那一格就停。"""
    if rule == "页首不是":
        return 28 if cols[0] == stop else 0
    if rule == "颜色":
        return cols.index(stop) if stop in cols else 28
    if rule == "序号":
        color, number = stop
        for k in (k for k in range(28) if cols[k] == color):
            pid = (read or cell_id)(k)
            if pid is None or pid >= number:
                return k
        return 28
    raise ValueError(f"不认识的停止规则 {rule}")


def one_gone(before: list, after: list, k: int) -> bool:
    """after 正好是 before 去掉第 k 只。最后一格来自下一页，不比。"""
    return after[:27] == (before[:k] + before[k + 1:])[:27]


def run_cat(cat: str, dry: bool = True, max_release: int = 500):
    """从第一页起扫一个系，放掉计划里的那种，扫到停止点为止。

    返回只数（只看时 = 会放的只数）；系打不开返回 None。中途对不上会停，原因在 LAST["problem"]。
    """
    p = PLAN[cat]
    color, ids, (rule, stop) = p["颜色"], set(p["序号"]), p["停止"]
    real = really(dry)
    LAST["problem"] = None
    if not open_cat(cat):
        LAST["problem"] = f"{cat} 打不开"
        return None
    n = 0
    for page in range(1, MAX_PAGES + 1):
        check_stop("放生")
        cols = stable_colors()
        if not cols:
            _problem(f"{cat} 第 {page} 页读不稳", "rel_unstable")
            return n
        stop_at = stop_index(cols, rule, stop)
        hit = [k for k in range(stop_at) if cols[k] == color]
        D.say(f"{cat} 第 {page} 页：{cols}；选中 {[k + 1 for k in hit]}"
              + (f"；第 {stop_at + 1} 格起停" if stop_at < 28 else ""))
        if not real:
            if hit:
                D.save(f"rel_look_{cat}_{page}")
            for k in hit[:max_release - n]:
                if not release_one(k, ids, color, dry=True):
                    return n
                n += 1
        while real and hit and n < max_release:
            check_stop("放生")
            k = hit[0]
            if not release_one(k, ids, color, dry=False):
                return n
            n += 1
            time.sleep(0.6)
            after = stable_colors()
            if not after or not one_gone(cols, after, k):
                # 放完有时仓库会自己跳页，回原页再比一次
                if not goto_page(page) or not one_gone(cols, after := stable_colors() or [None] * 28, k):
                    _problem(f"{cat} 第 {page} 页放生后格子对不上", "rel_grid_mismatch")
                    return n
            cols = after
            stop_at = stop_index(cols, rule, stop)
            hit = [i for i in range(stop_at) if cols[i] == color]
        if n >= max_release:
            D.say(f"到上限 {max_release} 只")
            break
        if stop_at < 28 or None in cols or not page_click(XY["下一页"]):
            break       # 到停止点 / 有空格说明是最后一页 / 翻不动了
    D.say(f"{cat}：{'已放生' if real else '会放生'} {n} 只")
    return n


def run_all(dry: bool = True, refresh: bool = True, cats=None) -> dict:
    """刷新、跟随 → 逐个系 → 关仓库。返回 {系: 只数}；某个系出问题后面的就不做了。"""
    out = {}
    LAST["problem"] = None
    if refresh and not D.mode_start():
        LAST["problem"] = "刷新或跟随失败"
        D.say("刷新/跟随失败，不放生")
        return out
    for cat in cats or PLAN:
        out[cat] = run_cat(cat, dry=dry)
        if LAST["problem"]:
            break
    D.close_storage()
    return out


# ---------- 只数不放 ----------

def count_color(cat: str, color: str):
    """数某个系里某种颜色有几只。不点格子。打不开或中途读不稳返回 None。"""
    if not open_cat(cat):
        return None
    n = 0
    for _ in range(MAX_PAGES):
        check_stop("数精灵")
        cols = stable_colors()
        if not cols:
            return None
        n += cols.count(color)
        if None in cols or not page_click(XY["下一页"]):
            return n
    return None


def count_ids(cat: str, ids, color: str, max_pages: int = MAX_PAGES, read=None):
    """数某个系里某种颜色的精灵按序号各有几只（逐格点开读，不放生）。

    返回 ({序号: 只数}, [(页, 格, 读到的)…不在 ids 里的], 看了几页)；打不开或读不稳返回 None。
    """
    if not open_cat(cat):
        return None
    count, other = {i: 0 for i in ids}, []
    page = 0
    while page < max_pages:
        page += 1
        check_stop("数精灵")
        cols = stable_colors()
        if not cols:
            return None
        for k in (k for k in range(28) if cols[k] == color):
            pid = (read or cell_id)(k)
            if pid in count:
                count[pid] += 1
            else:
                other.append((page, k + 1, pid))
        if None in cols or not page_click(XY["下一页"]):
            break
    return count, other, page


# ---------- 命令行 ----------

def look(what: str) -> bool:
    """只看：列出会选中的格子、序号、颜色并存图。绝不点放生。"""
    if what == "依卢":
        from pilot.modes.yilu import release_today_yilu

        ok = release_today_yilu(dry=True)
    elif what in PLAN:
        ok = run_cat(what, dry=True) is not None and not LAST["problem"]
    else:
        D.say(f"没有 {what}。可用：{' '.join(PLAN)} 依卢")
        return False
    D.save(f"rel_look_{what}_end")
    D.close_storage()
    return bool(ok)


def main(argv=None) -> int:
    """退出码：0 = 看完且都对得上，1 = 有对不上的，2 = 命令写错。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2 or argv[0] != "look":
        D.say("用法：python -m pilot.modes.release look " + "|".join([*PLAN, "依卢"]))
        return 2
    return 0 if look(argv[1]) else 1


if __name__ == "__main__":
    # 换成正式名字再跑，LAST 只有一份
    from pilot.modes import release

    sys.exit(release.main())

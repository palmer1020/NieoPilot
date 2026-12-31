"""经验分配器和融合。"""
import numpy as np
import pytest

from pilot.modes import fusion_level as F
from pilot.modes import fusion_run as R
from pilot.modes import release, shared
from pilot.see.colors import PAL, PET_COLORS

BLUE, WHITE, DEEP = (60, 140, 220), (255, 255, 255), (20, 60, 130)


def canvas(*rects):
    a = np.full((700, 1200, 3), 90, np.uint8)
    for (x0, y0, x1, y1), color in rects:
        a[y0:y1, x0:x1] = color
    return a


ALLOC = [((240, 170, 940, 185), (90, 170, 230)), ((560, 446, 650, 466), WHITE), ((780, 240, 940, 400), DEEP)]
SWAP = [((430, 190, 770, 560), WHITE), ((500, 520, 570, 550), (110, 110, 110)), ((622, 520, 695, 550), BLUE)]


def patch(monkeypatch, **fakes):
    for name, f in {"say": lambda *a: None, "save": lambda *a: None, "click": lambda *a, **k: None, **fakes}.items():
        monkeypatch.setitem(vars(shared), name, f)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch, tmp_path):
    monkeypatch.setattr(F.time, "sleep", lambda s: None)
    monkeypatch.setattr(R, "LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("NIEO_INSTANCE", "alt")


# ---------- 经验分配器 ----------

def test_alloc_screens_told_apart(monkeypatch):
    patch(monkeypatch, dialog_kind=lambda a: None)
    a, s = canvas(*ALLOC), canvas(*ALLOC, *SWAP)
    assert F.alloc_open(a) and not F.swap_up(a)
    assert F.swap_up(s) and not F.alloc_open(s)
    assert not F.alloc_open(canvas()) and not F.swap_up(canvas())


def test_pid_may_have_extra_first_digit():
    assert F.pid_is(471, 471) and F.pid_is(3471, 471)
    assert not F.pid_is(33471, 471) and not F.pid_is(472, 471) and not F.pid_is(None, 471)


class Box:
    """假输入框：自带一个 0，打的数字插在它前面；关掉重开才回到 0。"""

    def __init__(self, monkeypatch, eat=0):
        self.text, self.reopened, self.eat = "0", 0, eat
        patch(monkeypatch, type_digits=self.type)
        monkeypatch.setattr(F, "read_value", lambda a=None: int(self.text))
        monkeypatch.setattr(F, "close_alloc", lambda: True)
        monkeypatch.setattr(F, "open_alloc", self.reopen)

    def type(self, s):
        self.text = (s[:-1] if self.eat else s) + self.text
        self.eat = max(0, self.eat - 1)

    def reopen(self):
        self.text, self.reopened = "0", self.reopened + 1
        return True


def test_set_value(monkeypatch):
    b = Box(monkeypatch)
    assert F.set_value(53200) and b.reopened == 0
    assert F.set_value(5120) and b.reopened == 1
    assert F.set_value(5120) and b.reopened == 1
    with pytest.raises(ValueError):
        F.set_value(5125)
    assert not Box(monkeypatch, eat=9).text == "" and not F.set_value(53200)      # 一直打不进去就不确认


def test_feed_checks_id_and_value(monkeypatch):
    fed = []
    monkeypatch.setattr(F, "set_value", lambda v: True)
    monkeypatch.setattr(F, "read_value", lambda a=None: 5120)
    monkeypatch.setattr(F, "alloc_pid", lambda a=None: 472)
    monkeypatch.setattr(F, "feed_selected", lambda replace=None: fed.append(1) or True)
    patch(monkeypatch, grab=lambda: None)
    assert not F.feed_slot(1, 5120, 471) and not F.feed_slot(1, 53200, 472) and not fed
    assert F.feed_slot(1, 5120, 472) and fed


@pytest.mark.parametrize("replace, where", [(None, "取消"), (0, "替换")])
def test_exp_dialogs(monkeypatch, replace, where):
    """确定分配 → 技能替换 → 分配器露出来。"""
    frames = [canvas(*ALLOC, *SWAP), canvas(*ALLOC)]
    clicks, now = [], [0.0]
    monkeypatch.setattr(F.time, "time", lambda: now.__setitem__(0, now[0] + 0.2) or now[0])

    def click(*xy, **k):
        clicks.append(xy)
        if xy == tuple(F.AL["替换"][where]):
            frames.pop(0)
    patch(monkeypatch, click=click, grab=lambda: frames[0], dialog_kind=lambda a: None, wait_box_change=lambda *a: 1)
    assert F.exp_dialogs(replace) == ["技能替换"]
    assert (tuple(F.AL["替换"]["旧技能"][0]) in clicks) is (replace == 0)


def test_unknown_box_stops(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(F.time, "time", lambda: now.__setitem__(0, now[0] + 1) or now[0])
    patch(monkeypatch, grab=canvas, dialog_kind=lambda a: None)
    assert F.exp_dialogs() is None


# ---------- 换组 ----------

def test_every_group_trait_is_in_the_list():
    assert all(t in R.TRAITS for g in R.GROUPS.values() for t in g)
    assert sum(len(g) for g in R.GROUPS.values()) == 40


def test_materials_are_never_our_own_pets():
    for cfg in R.RECIPES.values():
        ids = {cfg["主"]["序号"], cfg["副"]["序号"], *cfg["喂"][:2]}
        assert not ids & release.KEEP and cfg["主"]["系"] in points() and cfg["副"]["系"] in points()
        assert PET_COLORS[cfg["主"]["序号"]] != PET_COLORS[cfg["副"]["序号"]]


def points():
    import json
    import os

    from pilot.base.config import DATA_DIR
    with open(os.path.join(DATA_DIR, "points", "新精灵仓库.json"), encoding="utf-8") as f:
        return json.load(f)


def test_room_and_next_group(monkeypatch):
    """12-26 那天的账：西格已有 反驳、坚韧、回避，精准组出了 3 颗粉珠没孵 → 换奇异组，最多 4 颗。"""
    st = {"已有": {"反驳": 1, "坚韧": 4, "回避": 1}, "没孵": {"10": 3}}
    left = R.room("西格", st)
    assert left["10"] == 0 and left["05"] == 4 and left["01"] == 4
    assert R.next_trait("西格", st) == "奇异"
    assert R.next_trait("西格", {"已有": {}, "没孵": {g: 4 for g in R.GROUPS}}) is None


def test_book_and_hatch(monkeypatch):
    pending = []
    monkeypatch.setattr(R.T, "pink_pending_add", lambda n, why="": pending.append(n))
    patch(monkeypatch)
    R.book_pink("西格", "奇异")
    assert R.load_state("西格")["没孵"] == {"05": 1} and pending == [1] and R.load_state("卡鲁")["没孵"] == {}
    assert R.main(["hatched", "西格", "飞空"]) == 0
    assert R.load_state("西格") == {"已有": {"飞空": 1}, "没孵": {"05": 0}}


# ---------- 转生仓 ----------

def result(bead=None, hat=False, red=False):
    rects = [((440, 290, 760, 430), WHITE), ((560, 430, 640, 455), BLUE)]
    if bead:
        rects.append(((480, 300, 520, 340), bead))
    if hat:
        rects.append(((680, 290, 720, 330), (240, 190, 40)))
    if red:
        rects.append(((545, 345, 595, 350), (230, 30, 30)))
    return canvas(*rects)


@pytest.mark.parametrize("a, want", [(result((230, 90, 170), hat=True), "粉珠"), (result((70, 20, 130), hat=True), "珠子"),
                                     (result(red=True), "失败"), (result(), None)])
def test_read_result(a, want):
    assert R.result_up(a) and R.read_result(a) == want
    assert not R.result_up(canvas(((0, 0, 1200, 700), WHITE)))      # 动画的白光


def test_list_cells():
    a = canvas()
    dx, dy = R.POD["毛球偏移"]
    x, y = R.POD["列表格子"][3]
    a[y + dy - 10:y + dy + 10, x + dx - 10:x + dx + 10] = PAL["黄"]
    assert R.list_colors(a) == [None, None, None, "黄", None, None] and not R.cell_selected(a, 3)
    a[y - 26, x - 50:x + 70] = (250, 220, 60)
    assert R.cell_selected(a, 3)


def furnace(monkeypatch, results, pairs=2):
    """每炉依次给出 results。"""
    log = {"fuse": [], "restored": 0, "cancel": []}
    monkeypatch.setattr(R, "fill_bag", lambda recipe, n: pairs)
    monkeypatch.setattr(R, "open_pod", lambda: True)
    monkeypatch.setattr(R, "close_pod", lambda: None)
    monkeypatch.setattr(R, "fuse_once", lambda recipe, trait: log["fuse"].append(trait) or results[len(log["fuse"]) - 1])
    monkeypatch.setattr(R, "restore", lambda: log.__setitem__("restored", log["restored"] + 1) or True)
    patch(monkeypatch, grab=lambda: None, dialog_kind=lambda a: None, clear_dialogs=lambda **k: 0,
          back_online=lambda **k: True, mode_start=lambda: log.__setitem__("started", log.get("started", 0) + 1) or True)
    return log


def test_run_retries_failure_once(monkeypatch):
    log = furnace(monkeypatch, ["失败", "珠子", "失败", "失败"])
    assert R.run("西格", 2, go=True) and len(log["fuse"]) == 4 and log["restored"] == 1 and log["started"] == 1


def test_run_stops_and_restores(monkeypatch):
    log = furnace(monkeypatch, ["缺材料"])
    assert not R.run("西格", 2, go=True) and len(log["fuse"]) == 1 and log["restored"] == 1


def test_default_never_fuses(monkeypatch):
    log = furnace(monkeypatch, [])
    assert R.main(["run", "西格"]) == 0 and not log["fuse"] and not log["restored"] and "started" not in log
    monkeypatch.setenv("NIEO_INSTANCE", "main")
    assert R.main(["run", "西格", "--go"]) == 0 and not log["fuse"]      # 大号还关着
    assert R.main(["run", "没有这个", "--go"]) == 2 and R.main([]) == 2


def test_absorb_pink_leaves_map_between(monkeypatch):
    """一颗吸三次，每次离开再回来；吸满才从没吸满挪到可以放。"""
    st = {"pending": 1, "pink": 0, "map": 1, "n": 0, "left": 0}

    def absorb(n, bead):
        st["map"], st["n"] = 54, st["n"] + 1
        return int(st["n"] == 3)

    def base():
        st["map"], st["left"] = 1, st["left"] + 1
        return True
    monkeypatch.setattr(R.T, "pink_pending", lambda: st["pending"])
    monkeypatch.setattr(R.T, "pink_pending_add", lambda n, why="": st.__setitem__("pending", st["pending"] + n))
    monkeypatch.setattr(R.T, "pink_add", lambda n, why="": st.__setitem__("pink", st["pink"] + n))
    monkeypatch.setattr(R.base_home, "a_ys_absorb", absorb)
    monkeypatch.setattr(R.base_home, "a_base", base)
    patch(monkeypatch, last_map=lambda: st["map"])
    assert R.absorb_pink() == 1 and st["pink"] == 1 and st["pending"] == 0 and st["left"] == 2

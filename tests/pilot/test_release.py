"""放生：只看不点、每一项对不上就停、停止规则。用假仓库跑，不开游戏。"""
import time
from types import SimpleNamespace

import numpy as np
import pytest

from pilot.modes import release, shared
from pilot.see.colors import PAL

BLANK = np.zeros((700, 1200, 3), int)


class Storage:
    """假仓库：pets = [(颜色, 序号)…]，按 28 格一页显示。"""

    def __init__(self, monkeypatch, pets, dialogs=("two2", "one")):
        self.pets, self.page, self.sel, self.box = list(pets), 0, None, None
        self.dialogs, self.queue, self.released, self.clicks = dialogs, [], [], []
        self.dates, self.after_release = "20261224", None
        for name, f in {
            "say": lambda *a: None, "save": lambda *a, **k: None, "grab": lambda: BLANK, "click": self.click,
            "ck": self.ck, "wait": lambda f, to=0: BLANK if f(BLANK) else None,
            "dialog_kind": lambda a: self.box, "storage_open": lambda a=None: True, "open_bag": lambda: True,
            "close_storage": lambda: True, "sto_first_page": self.first, "mode_start": lambda: True,
        }.items():
            monkeypatch.setitem(vars(shared), name, f)
        monkeypatch.setattr(release, "cell_colors", lambda a: self.colors())
        monkeypatch.setattr(release, "selected", lambda a, k: self.sel == k)
        monkeypatch.setattr(release, "display_ready", lambda a=None: True)
        monkeypatch.setattr(release, "read_id", lambda a=None: self.view()[self.sel][1])
        monkeypatch.setattr(release, "read_got_date", lambda a=None: self.dates)
        monkeypatch.setattr(release, "page_click", self.next)
        self.now = 0.0
        monkeypatch.setattr(release, "time", SimpleNamespace(time=lambda: self.now, sleep=self.sleep,
                                                             strptime=time.strptime))
        monkeypatch.setattr(release, "check_stop", lambda where="": None)
        monkeypatch.delenv("NIEO_NO_RELEASE", raising=False)
        monkeypatch.setitem(release.DATA, "大号可以放生", True)
        self.monkeypatch = monkeypatch

    def sleep(self, s):
        self.now += s

    def view(self):
        v = self.pets[self.page * 28:self.page * 28 + 28]
        return v + [(None, None)] * (28 - len(v))

    def colors(self):
        return [c for c, _ in self.view()]

    def first(self):
        self.page = 0
        return True

    def next(self, xy):
        if (self.page + 1) * 28 >= len(self.pets):
            return False
        self.page += 1
        return True

    def click(self, x, y):
        self.clicks.append((x, y))
        if self.box:
            confirm = (x, y) == (release.ONE_OK if self.box == "one" else self.box in release.TWO_KINDS and release.two_xy(self.box))
            if self.box != "one" and confirm:
                self.released.append(self.pets.pop(self.page * 28 + self.sel))
                if self.after_release:
                    self.after_release(self)
            self.box = self.queue.pop(0) if self.queue and confirm else None
            return
        for k in range(28):
            if release.cell(k) == (x, y):
                self.sel = k

    def ck(self, name):
        self.clicks.append(name)
        if name == "新精灵仓库.放生":
            self.queue = list(self.dialogs)
            self.box = self.queue.pop(0)


NIAO, STOP = ("青", 416), ("棕", 1)


def pressed(st):
    return "新精灵仓库.放生" in st.clicks


def test_default_only_looks(monkeypatch):
    st = Storage(monkeypatch, [("灰", 310), NIAO, NIAO, STOP, NIAO])
    assert release.run_cat("超能系") == 2
    assert not pressed(st) and len(st.pets) == 5


def test_run_all_and_look_never_press(monkeypatch):
    st = Storage(monkeypatch, [NIAO, NIAO])
    assert release.run_all(cats=["超能系"]) == {"超能系": 2}
    assert release.main(["look", "超能系"]) == 0
    assert release.main(["release", "超能系"]) == 2
    assert not pressed(st)


def test_main_needs_permission(monkeypatch):
    """大号没准许就只看；小号不受影响。"""
    st = Storage(monkeypatch, [NIAO])
    monkeypatch.setitem(release.DATA, "大号可以放生", False)
    monkeypatch.setattr(release, "instance", lambda: "main")
    assert release.run_cat("超能系", dry=False) == 1 and not pressed(st)
    monkeypatch.setattr(release, "instance", lambda: "alt")
    assert release.really(False)


def test_env_switch_beats_dry_false(monkeypatch):
    st = Storage(monkeypatch, [NIAO])
    monkeypatch.setenv("NIEO_NO_RELEASE", "1")
    assert release.run_cat("超能系", dry=False) == 1
    assert not pressed(st)


@pytest.mark.parametrize("value", [None, 0, "", "False"])
def test_only_literal_false_is_real(monkeypatch, value):
    st = Storage(monkeypatch, [NIAO])
    release.run_cat("超能系", dry=value)
    assert not pressed(st)


def test_real_release_until_stop_color(monkeypatch):
    st = Storage(monkeypatch, [("灰", 310), NIAO, ("灰", 310), NIAO, STOP, NIAO])
    assert release.run_cat("超能系", dry=False) == 2
    assert st.released == [NIAO, NIAO]
    assert st.pets == [("灰", 310), ("灰", 310), STOP, NIAO]
    assert release.LAST["problem"] is None


def test_real_release_across_pages(monkeypatch):
    st = Storage(monkeypatch, [("灰", 310)] * 28 + [NIAO, NIAO])
    assert release.run_cat("超能系", dry=False) == 2
    assert len(st.pets) == 28


def test_max_release(monkeypatch):
    st = Storage(monkeypatch, [NIAO] * 5)
    assert release.run_cat("超能系", dry=False, max_release=2) == 2
    assert len(st.pets) == 3


@pytest.mark.parametrize("bad_id", [417, None, 270])
def test_wrong_id_stops_everything(monkeypatch, bad_id):
    st = Storage(monkeypatch, [("青", bad_id), NIAO])
    assert release.run_cat("超能系", dry=False) == 0
    assert not pressed(st) and release.LAST["problem"]


def test_unstable_id_is_refused(monkeypatch):
    st = Storage(monkeypatch, [NIAO])
    reads = iter([416, 418])
    monkeypatch.setattr(release, "read_id", lambda a=None: next(reads))
    assert release.run_cat("超能系", dry=False) == 0
    assert not pressed(st)


def test_flickering_grid_stops(monkeypatch):
    st = Storage(monkeypatch, [NIAO])
    monkeypatch.setattr(release, "cell_colors", lambda a: ["青"] + [st.now] * 27)
    assert release.run_cat("超能系", dry=False) == 0
    assert not pressed(st) and release.LAST["problem"]


def test_own_pets_refused_even_if_listed(monkeypatch):
    st = Storage(monkeypatch, [("蓝绿", 270)])
    assert not release.release_one(0, {270}, "蓝绿", dry=False)
    assert not pressed(st)


def test_plan_never_lists_own_pets():
    assert not {i for p in release.PLAN.values() for i in p["序号"]} & release.KEEP


def test_dialog_already_open_refused(monkeypatch):
    st = Storage(monkeypatch, [NIAO])
    st.box = "two"
    assert not release.release_one(0, {416}, "青", dry=False)
    assert st.clicks == []


def test_unexpected_first_dialog_is_not_confirmed(monkeypatch):
    st = Storage(monkeypatch, [NIAO, NIAO], dialogs=("one",))
    assert release.run_cat("超能系", dry=False) == 0
    assert st.released == [] and release.ONE_OK not in st.clicks


def test_second_two_button_dialog_is_cancelled(monkeypatch):
    """确认之后又冒出一个左右框：不点确认，点取消，停。"""
    st = Storage(monkeypatch, [NIAO, NIAO], dialogs=("two2", "two"))
    monkeypatch.setitem(vars(shared), "wait", lambda f, to=0: BLANK)
    assert release.run_cat("超能系", dry=False) == 0
    assert len(st.released) == 1
    assert st.clicks[-1] == release.two_xy("two", confirm=False)


def test_grid_mismatch_stops(monkeypatch):
    st = Storage(monkeypatch, [NIAO, ("灰", 310), NIAO, NIAO])
    st.after_release = lambda s: s.pets.pop()       # 多少了一只
    assert release.run_cat("超能系", dry=False) == 1
    assert release.LAST["problem"] and len(st.released) == 1


def test_page_jump_is_recovered(monkeypatch):
    st = Storage(monkeypatch, [("灰", 310)] * 28 + [("灰", 310)] * 3 + [NIAO, ("灰", 310), NIAO])
    st.after_release = lambda s: setattr(s, "page", 0)
    assert release.run_cat("超能系", dry=False) == 2
    assert release.LAST["problem"] is None


def test_run_all_stops_after_problem(monkeypatch):
    Storage(monkeypatch, [("青", 999)])
    assert release.run_all(dry=False) == {"超能系": 0}


def test_run_all_needs_refresh(monkeypatch):
    st = Storage(monkeypatch, [NIAO])
    monkeypatch.setitem(vars(shared), "mode_start", lambda: False)
    assert release.run_all(dry=False) == {} and st.clicks == []


def test_stop_index():
    cols = ["蓝绿", "灰", "蓝绿"] + [None] * 25
    assert release.stop_index(cols, "颜色", "灰") == 1
    assert release.stop_index(cols, "颜色", "棕") == 28
    assert release.stop_index(cols, "页首不是", "蓝绿") == 28
    assert release.stop_index(cols, "页首不是", "灰") == 0
    ids = {0: 100, 2: 667}
    assert release.stop_index(cols, "序号", ["蓝绿", 600], ids.get) == 2
    assert release.stop_index(cols, "序号", ["蓝绿", 700], ids.get) == 28
    assert release.stop_index(cols, "序号", ["蓝绿", 700], lambda k: None) == 0


def test_counts(monkeypatch):
    st = Storage(monkeypatch, [("灰", 310)] * 30 + [("灰", 214)])
    assert release.count_color("超能系", "灰") == 31
    assert release.count_ids("超能系", {310}, "灰") == ({310: 30}, [(2, 3, 214)], 2)
    assert not pressed(st)


def test_read_got_date(monkeypatch):
    for raw, want in (("2026-12-24", "20261224"), ("2201220", None), ("20261340", None), (None, None)):
        monkeypatch.setitem(vars(shared), "read_digits", lambda a, box, raw=False, v=raw: v)
        assert release.read_got_date(BLANK) == want


def test_cell_colors_selected_and_ready():
    a = np.full((700, 1200, 3), 255)
    x, y = release.cell(8)
    a[y - 5:y + 5, x - 5:x + 5] = PAL["青"]
    assert release.cell_colors(a) == [None] * 8 + ["青"] + [None] * 19
    assert not release.selected(a, 8)
    a[y - 33:y - 30, x - 20:x + 20] = (246, 250, 21)
    assert release.selected(a, 8) and not release.selected(a, 9)
    x0, y0, x1, y1 = release.XY["展示字区"]
    assert release.display_ready(a)
    a[y0:y1, x0:x1] = (10, 30, 80)
    assert not release.display_ready(a)

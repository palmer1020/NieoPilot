"""基地：认面板、元神选珠、孵化和出蛋什么时候点、什么时候不点。画面和点击都是假的。"""
import types

import numpy as np
import pytest

from pilot.modes import base_home as B
from pilot.modes import shared
from pilot.modes import timers as T
from pilot.see.colors import PAL


def blank(v=0):
    return np.full((700, 1200, 3), v, int)


class Clock:
    def __init__(self):
        self.now = 1_772_600_000.0      # 周三，离周末尾很远

    def time(self):
        self.now += 0.001
        return self.now

    def sleep(self, s):
        self.now += s


@pytest.fixture
def ui(monkeypatch, tmp_path):
    """tpls 里的模板名算「对得上」；have 是磁盘上有图的模板。"""
    clock = Clock()
    s = types.SimpleNamespace(clock=clock, clicks=[], saves=[], tpls=set(), have=set(), frame=blank(),
                              on_click=None, boxes=[], cleared=1, map=500001, handled=[])
    for m in (B, T):
        monkeypatch.setattr(m, "time", clock)
    monkeypatch.setattr(T, "_path", lambda: str(tmp_path / "t.json"))
    monkeypatch.setattr(T, "instance", lambda: "main")
    monkeypatch.setattr(B, "instance", lambda: "main")
    monkeypatch.setattr(B, "check_stop", lambda *a: None)

    def click(x, y, **kw):
        s.clicks.append((x, y))
        if s.on_click:
            s.on_click((x, y))

    def wait(f, to, dt=0.1):
        end = clock.time() + to
        while clock.time() < end:
            if f(s.frame):
                return s.frame
            clock.sleep(dt)
        return None

    def handle(**kw):
        s.handled.append(kw)
        out, s.boxes = s.boxes, []
        return out

    fakes = {
        "say": lambda *a: None, "save": lambda name, a=None: s.saves.append(name), "grab": lambda: s.frame,
        "click": click, "wait": wait, "ck": lambda k: s.clicks.append(k), "last_map": lambda: s.map,
        "match": lambda a, name, x, y, thr=15.0: name in s.tpls,
        "tpl": lambda name: np.full((2, 2, 3), 77, int) if name in s.have else None,
        "ui_stable": lambda box, **kw: s.frame, "clear_dialogs": lambda **kw: s.cleared, "handle_dialogs": handle,
        "diff": lambda a, b, box: 0.0, "dlg": lambda a: "框" in s.tpls,
        "dialog_kind": lambda a: "one" if "框" in s.tpls else None,
        "map_pt": lambda name, mid=None: (379, 292),
    }
    for name, f in fakes.items():
        monkeypatch.setitem(vars(shared), name, f)
    return s


# ---------- 认画面 ----------

def test_dash_needs_green_battery_and_gray_close():
    a = blank()
    a[380:396, 515:530] = (100, 230, 100)
    assert not B.dash_open(a)
    a[380:396, 670:686] = (150, 150, 150)
    assert B.dash_open(a)
    a[380:396, 670:686] = (200, 120, 120)
    assert not B.dash_open(a)


def _ring(points):
    a = blank(120)
    a[380:396, 515:530] = (100, 230, 100)
    a[380:396, 670:686] = (150, 150, 150)
    for x, y in points:
        a[y - 20:y + 20, x - 20:x] = 255
        a[y - 20:y + 20, x:x + 20] = 0
    return a


def test_ring_pages():
    first, second = B.PANEL["第一页按钮"], B.PANEL["第二页按钮"]
    assert B.ring_page(_ring(first[:4])) == 1       # 允许一个位置被挡
    assert B.ring_page(_ring(second)) == 2
    assert B.ring_page(_ring([])) is None
    assert B.ring_page(blank()) is None


def test_nono_is_black_face_in_blue_shell():
    pytest.importorskip("cv2")
    a = blank(200)
    a[392:410, 208:232] = 0                         # 黑脸，还没有蓝壳
    assert B.nono_pos(a) is None
    a[384:392, 200:240] = (30, 120, 230)
    a[410:418, 200:240] = (30, 120, 230)
    x, y = B.nono_pos(a)
    assert abs(x - 220) <= 1 and abs(y - 401) <= 1


def _peiyu():
    """培育仓底板，颜色照真机。"""
    a = blank(230)
    a[190:560, 300:870] = (0, 51, 102)
    a[180:440, 340:840] = (0, 101, 204)
    return a


def _hatcher(button, icons=(120, 120, 120)):
    a = _peiyu()
    a[230:370, 390:510] = (240, 150, 40)
    for x in B.PEIYU["照顾"].values():
        a[x[1] - 25:x[1] + 25, x[0] - 25:x[0] + 25] = icons
    x0, y0, x1, y1 = B.PEIYU["按钮位置"][button]
    a[y0:y1, x0:x1] = (195, 205, 215)
    return a


def test_hatcher_state_by_button_place_and_icon_color():
    red = (250, 60, 60)
    assert B.hatch_state(_hatcher("领取精灵")) == 1
    assert B.hatch_state(_hatcher("开始孵化")) == 2
    assert B.hatch_state(_hatcher("快速孵化", red)) == 3
    assert B.hatch_state(_hatcher("领取精灵", red)) == 0    # 对不上就不猜
    assert B.hatch_state(_peiyu()) == 0 and B.hatch_state(blank(230)) == 0


def test_peiyu_pages():
    a = _peiyu()
    assert B.peiyu_open(a) and not B.peiyu_main(a) and not B._pet_card(a)
    a[495:528, 540:645] = (190, 130, 20)            # 金色的「开始繁殖」
    assert B.peiyu_main(a) and not B._list_open(a)
    a[140:540, 420:780] = (50, 164, 229)            # 选精灵的小窗盖在上面
    assert B.peiyu_open(a) and B._list_open(a) and not B.peiyu_main(a)
    card = blank(230)
    card[130:165, 750:790] = (20, 100, 200)
    assert B._pet_card(card) and not B._pet_card(blank(230))


def test_bead_page_by_white_cells(monkeypatch):
    monkeypatch.setattr(B, "ys_panel", lambda a: True)
    a = blank(80)
    assert not B.ys_B(a)
    a[320:350, 283:363] = 255
    assert B.ys_B(a)


def test_yuanshen_done_or_running_by_record(ui, monkeypatch):
    monkeypatch.setattr(B, "ys_panel", lambda a: True)
    a = blank()
    assert not B.ys_A(a) and not B.ys_C(a)          # 没记过开始，不猜
    T.ys_started()
    assert B.ys_C(a) and not B.ys_A(a)
    ui.clock.sleep(T.ys_duration(0) + 1)
    assert B.ys_A(a) and not B.ys_C(a)
    a[320:400, 283:363] = 255                       # 选珠页两样都不是
    assert not B.ys_A(a) and not B.ys_C(a)


def test_yuanshen_failure_closes_its_panel(ui, monkeypatch):
    """认不出状态时面板要关掉，不然挡住后面的孵化。"""
    monkeypatch.setattr(B, "ys_panel", lambda a: not ui.clicks)
    assert B._ys_fail("ys_unknown", "认不出") is False
    assert ui.clicks == [tuple(B.YS["选珠关闭"])]
    assert B._ys_fail("ys_unknown", "没开") is False      # 没面板就不点
    assert len(ui.clicks) == 1


# ---------- 元神 ----------

@pytest.fixture
def beads(ui, monkeypatch):
    """pages：每页有哪些珠；点下一页就翻。确认后进入进行中。"""
    st = types.SimpleNamespace(pages=[[(0, "purple")]], at=0, starts=True, started=False)

    def on_click(p):
        if p == tuple(B.YS["下一页"]) and st.at < len(st.pages) - 1:
            st.at += 1
            ui.frame = blank(st.at)
        if p == tuple(B.YS["选珠确认"]) and st.starts:
            st.started = True

    ui.on_click = on_click
    monkeypatch.setitem(vars(shared), "diff", lambda a, b, box: 9.0 if a[0, 0, 0] != b[0, 0, 0] else 0.0)
    monkeypatch.setattr(B, "ys_beads", lambda a: st.pages[st.at])
    monkeypatch.setattr(B, "ys_B", lambda a: not st.started)
    monkeypatch.setattr(B, "_ys_x_low", lambda a: st.started)
    monkeypatch.setattr(B, "_ys_close", lambda xy: ui.clicks.append(tuple(xy)) or True)
    return st


def test_normal_bead_without_paging(ui, beads):
    assert B._ys_pick(ui.frame) == "ok"
    assert tuple(B.YS["下一页"]) not in ui.clicks and T.ys_n() == 1


def test_pink_bead_is_searched_and_counted_down(ui, beads):
    ui.have = {"yuanshen_bead_pink.png"}
    T.pink_set(2)
    beads.pages = [[(0, "purple")], [(0, "green"), (3, "pink")]]
    assert B._ys_pick(ui.frame) == "ok"
    assert (B.YS["珠子格x"][3], B.YS["珠子格y"]) in ui.clicks and T.pink_count() == 1


def test_pink_not_found_resets_count_and_retries(ui, beads):
    ui.have = {"yuanshen_bead_pink.png"}
    T.pink_set(1)
    beads.pages = [[(0, "purple")], [(1, "green")]]
    assert B._ys_pick(ui.frame) == "retry"
    assert T.pink_count() == 0 and tuple(B.YS["选珠确认"]) not in ui.clicks


def test_missing_pink_template_keeps_count(ui, beads):
    T.pink_set(1)
    assert B._ys_pick(ui.frame) == "ok"
    assert T.pink_count() == 1


def test_purple_bead_picture_and_button_position():
    """真机裁的紫珠图放回五个格子，每格都认得出；空画面认不出。"""
    bead = shared.tpl("yuanshen_bead_purple.png")
    a = blank()
    for x in B.YS["珠子格x"]:
        a[320:400, x - 40:x + 40] = bead
    assert B.ys_beads(a) == [(i, "purple") for i in range(5)] and B.ys_beads(blank()) == []
    x_btn = shared.tpl("ys_x_btn.png")
    for (x, y), low in (((874, 119), False), ((862, 125), True)):
        a = blank()
        a[y:y + x_btn.shape[0], x:x + x_btn.shape[1]] = x_btn
        assert B.ys_panel(a) and B._ys_x_low(a) is low


def test_start_not_seen_is_not_recorded(ui, beads):
    beads.starts = False
    assert B._ys_pick(ui.frame) == "fail"
    assert "ys_start" not in T.load() and T.load()["fail_ys"] == 1


def test_no_beads_absorbs_only_once(ui, monkeypatch):
    calls = []
    monkeypatch.setattr(B, "to_nono_ring", lambda: True)
    monkeypatch.setattr(B, "_ring_first_page", lambda: True)
    monkeypatch.setattr(B, "ys_B", lambda a: True)
    monkeypatch.setattr(B, "_ys_pick", lambda a: "empty")
    monkeypatch.setattr(B, "a_ys_absorb", lambda n: calls.append(n) or n)
    assert not B.a_yuanshen(refresh=False)
    assert calls == [B.YS["珠子用完时复形几个"]] and T.load()["fail_ys"] == 1


def test_week_tail_does_not_pick(ui, monkeypatch):
    monkeypatch.setattr(B, "to_nono_ring", lambda: True)
    monkeypatch.setattr(B, "_ring_first_page", lambda: True)
    monkeypatch.setattr(B, "ys_B", lambda a: True)
    monkeypatch.setattr(B, "_ys_close", lambda xy: True)
    monkeypatch.setattr(T, "ys_can_start", lambda *a: False)
    monkeypatch.setattr(B, "_ys_pick", lambda a: pytest.fail("不该开始"))
    assert B.a_yuanshen(refresh=False) and "fail_ys" not in T.load()


def test_absorb_stops_at_other_box(ui):
    ui.map, ui.tpls = 54, {"框"}
    assert B.a_ys_absorb(1, bead="粉珠") == 0        # 粉珠没满也弹单按钮框
    assert ui.handled == [{"two": "cancel", "quiet": 0.8}] and "ys_absorb_other" in ui.saves
    ui.map = 105
    assert B.a_ys_absorb(5) == 5


# ---------- 孵化 ----------

@pytest.fixture
def hatch(ui, monkeypatch):
    """state 是孵蛋器状态，eggs 是库存蛋。"""
    h = types.SimpleNamespace(state=2, eggs=1, bred=0, cared=0, breed_ok=True)

    def on_click(p):
        if p == tuple(B.PEIYU["领取精灵"]):
            h.state = 2
        if p == tuple(B.PEIYU["开始孵化"]) and h.eggs:
            h.state, h.eggs = 3, h.eggs - 1

    def breed():
        h.bred += 1
        h.eggs += h.breed_ok
        if h.breed_ok:
            T.stamp("breed")
        return h.breed_ok

    ui.on_click = on_click
    monkeypatch.setattr(B, "hatch_state", lambda a: h.state)
    monkeypatch.setattr(B, "open_fudanqi", lambda: (ui.frame, h.state))
    monkeypatch.setattr(B, "close_peiyu", lambda: True)
    monkeypatch.setattr(B, "has_egg", lambda a: h.eggs > 0)
    monkeypatch.setattr(B, "a_breed", breed)
    monkeypatch.setattr(B, "_care", lambda: setattr(h, "cared", h.cared + 1))
    return h


def test_breeds_before_touching_hatcher(hatch):
    hatch.eggs = 0
    assert B.a_hatch()
    assert (hatch.bred, hatch.state, hatch.cared) == (1, 3, 1) and "hatch_start" in T.load()


def test_claim_then_start_next(hatch, ui):
    hatch.state = 1
    assert B.a_hatch(breed=False)
    assert ui.clicks == [tuple(B.PEIYU["领取精灵"]), tuple(B.PEIYU["开始孵化"])]
    d = T.load()
    assert d["hatch_start"] > d["hatch_claim"]


def test_running_is_left_alone_and_does_not_pay_twice(hatch, ui):
    T.stamp("hatch_start")
    hatch.state = 3
    assert B.a_hatch() and B.a_hatch()
    assert hatch.bred == 1 and ui.clicks == []


def test_running_without_record_is_a_failure(hatch):
    hatch.state = 3
    assert not B.a_hatch(breed=False)
    assert T.load()["fail_hatch"] == 1


def test_no_egg_with_breeding_off(hatch, ui):
    hatch.eggs = 0
    assert not B.a_hatch(breed=False)
    assert hatch.bred == 0 and ui.clicks == []


def test_failed_breed_is_not_retried_same_call(hatch):
    hatch.eggs, hatch.breed_ok = 0, False
    assert not B.a_hatch(breed=True)
    assert hatch.bred == 1


def test_config_switch_turns_breeding_off(hatch, monkeypatch):
    monkeypatch.setitem(B.BREED, "开", False)
    assert B.a_hatch() and hatch.bred == 0


def test_unknown_state_clicks_nothing(hatch, ui):
    hatch.state = 0
    assert not B.a_hatch(breed=False) and ui.clicks == []


# ---------- 出蛋 ----------

@pytest.fixture
def breed(ui, monkeypatch):
    b = types.SimpleNamespace(slots=(True, True))
    monkeypatch.setattr(B, "breed_bag2_ready", lambda: True)
    monkeypatch.setattr(B, "_to_peiyu_main", lambda: True)
    monkeypatch.setattr(B, "breed_slots", lambda a: b.slots)
    monkeypatch.setattr(B, "_pick_in_list", lambda c: False)
    return b


START = tuple(B.BREED["开始繁殖"])


def test_breed_pays_and_counts(ui, breed):
    ui.boxes = [("two", "confirm")]
    assert B.a_breed() and ui.clicks == [START]
    assert T.load()["breed_n"] == 1


def test_paid_but_no_success_box_still_counts(ui, breed):
    ui.boxes, ui.cleared = [("two", "confirm")], 0
    assert not B.a_breed()
    assert T.load()["breed_n"] == 1


def test_no_confirm_box_means_not_paid(ui, breed):
    assert not B.a_breed()
    assert "breed_n" not in T.load()


def test_one_empty_slot_never_starts(ui, breed):
    breed.slots = (True, False)
    assert not B.a_breed()
    assert START not in ui.clicks


def test_dry_run_only_looks(ui, breed):
    assert B.a_breed(dry=True) and ui.clicks == []


def test_daily_cap(ui, breed, monkeypatch):
    monkeypatch.setitem(B.BREED, "每天最多", 1)
    ui.boxes = [("two", "confirm")]
    assert B.a_breed() and B.a_breed()
    assert ui.clicks == [START]


def test_only_main_account_breeds(ui, monkeypatch):
    monkeypatch.setattr(B, "instance", lambda: "other")
    monkeypatch.setitem(vars(shared), "bag2_open", lambda: pytest.fail("不该动小号的背包"))
    assert not B.breed_bag2_ready()


def test_list_picks_only_a_unique_color(ui, monkeypatch):
    opened = [True]
    monkeypatch.setattr(B, "_list_open", lambda a: opened[0])
    ui.on_click = lambda p: p == tuple(B.BREED["小窗确认"]) and opened.__setitem__(0, False)

    def ball(a, i):
        x, y = B.BREED["小窗格子"][i]
        a[y + 20:y + 30, x + 25:x + 35] = PAL["亮紫"]

    ui.frame = blank(255)
    ball(ui.frame, 2)
    assert B._pick_in_list("亮紫")
    assert ui.clicks[0] == (445 + 75, 333 + 30)

    ui.clicks.clear()
    opened[0] = True
    ball(ui.frame, 4)
    assert not B._pick_in_list("亮紫")
    assert ui.clicks == [tuple(B.BREED["小窗关闭"])]


def test_slots_by_furball_color():
    a = blank()
    a[300:360, 440:500] = PAL["亮紫"]
    assert B.breed_slots(a) == (True, False)
    a[300:360, 680:740] = PAL["粉"]
    assert B.breed_slots(a) == (True, True)


# ---------- 回基地 ----------

def test_gift_wait_is_long_only_once_a_day(ui, monkeypatch):
    waits = []
    ui.map = 5
    monkeypatch.setitem(vars(shared), "clear_dialogs", lambda **kw: waits.append(kw["first_to"]) or 1)
    monkeypatch.setitem(vars(shared), "reader", lambda: types.SimpleNamespace(wait_map=lambda m, t: True))
    assert B.a_base() and B.a_base()
    assert waits == [3.0, 0.8] and ui.clicks == ["新系统.基地"] * 2


def test_base_not_loaded(ui, monkeypatch):
    ui.map = 5
    monkeypatch.setitem(vars(shared), "reader", lambda: types.SimpleNamespace(wait_map=lambda m, t: False))
    assert not B.a_base() and ui.saves == ["base_fail"]

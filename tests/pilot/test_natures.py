"""性格、刷性格、小号重配。"""
import numpy as np
import pytest

from pilot.modes import alt_trainer as T
from pilot.modes import bag_two, ev_plan, release, shared
from pilot.modes import gene_nature as G
from pilot.see.colors import PAL
from pilot.see.natures import FIVE, NATURES, nature_of, raw_stats, with_nature

# 真实面板：306，100 级、个体 31，学习力防 254、体 252、速 4，性格顽皮
PET_306 = {"atk": 276, "def": 314, "satk": 203, "sdef": 220, "sp": 209, "hp": 452}


def panel(pid=306, dv=31, lv=100, ev=None, **stats):
    ev = ev or {}
    return {"id": pid, "lv": lv, "dv": dv, **PET_306, **stats, **{"ev_" + s: ev.get(s, 0) for s in G.STATS}}


def patch(monkeypatch, **fakes):
    for name, f in {"say": lambda *a: None, "save": lambda *a: None, "close_bag": lambda: True, **fakes}.items():
        monkeypatch.setitem(vars(shared), name, f)


# ---------- 性格 ----------

def test_every_nature_is_told_apart():
    raw = raw_stats(PET_306, "顽皮")
    base = {s: min(r) for s, r in raw.items()}
    for name in NATURES:
        assert nature_of({s: with_nature(base[s], name, s) for s in FIVE}, raw) == name
    assert nature_of({**PET_306, "sp": 300}, raw) is None
    assert with_nature(222 * 4 + 254, "顽皮", "def") == 314       # 先取整会算成 313


def test_naughty_raises_defence():
    """顽皮加防御、调皮加攻击，以前写反过。"""
    assert ev_plan.up_of("顽皮") == "def" and ev_plan.up_of("调皮") == "atk" and ev_plan.up_of("平衡") is None
    assert {row[0] for row in ev_plan.SHEET.values()} <= set(NATURES)


# ---------- 刷性格 ----------

def chooser(pets):
    """画一个选择框：每格一种颜色的毛球和 5 颗宝石。"""
    a = np.zeros((700, 1200, 3), np.uint8)
    g = G.DATA["个体宝石"]
    for i, y in enumerate(g["行"]):
        for j, xs in enumerate((g["左列"], g["右列"])):
            color, dv = pets[2 * i + j] if 2 * i + j < len(pets) else (None, 0)
            for x, bit in zip(xs, G.GEM_BITS):
                a[y, x] = (250, 200, 0) if dv & bit else g["空的颜色"]
            if color:
                cx, cy = G.DATA["选择框格子"][2 * i + j]
                a[cy - 10:cy + 10, cx - 10:cx + 10] = PAL[color]
    return a


def test_gems_and_fur():
    a = chooser([("灰", 31), ("红", 18), ("灰", 5)])
    assert G.gems(a) == [31, 18, 5, 0, 0, 0]
    assert G.fur(a, G.DATA["选择框格子"][1]) == "红" and G.fur(a, G.DATA["选择框格子"][5]) is None


def test_choose_by_dv_and_color(monkeypatch):
    """选择框顺序和背包不一样，个体相同也要按颜色分开。"""
    color = G.PET_COLORS[306]
    before = chooser([("灰", 7), (color, 7), ("灰", 5)])
    after = np.zeros_like(before)
    x, y = G.DATA["左预览"]
    after[y - 10:y + 10, x - 10:x + 10] = PAL[color]
    clicks, frames = [], [before]

    def click(*xy, ui=False):
        clicks.append(xy)
        if xy == tuple(G.DATA["选择框确认"]):
            frames[0] = after
    monkeypatch.setattr(G.time, "sleep", lambda s: None)
    patch(monkeypatch, click=click, grab=lambda: frames[0], wait=lambda f, to: frames[0] if f(frames[0]) else None)
    bag = [{"id": 306, "dv": 7}, {"id": 310, "dv": 5}, {"id": 310, "dv": 7}]
    G.choose("选左边", "左预览", bag[0], bag)
    bx, by = G.DATA["选择框格子"][1]
    assert clicks[1] == (bx + 70, by - 8)
    with pytest.raises(G.Halt):
        G.choose("选左边", "左预览", {"id": 306, "dv": 7}, bag[:2])      # 个体对不上


def wash(monkeypatch, results, shiny=2, **change):
    """每次重组后性格依次变成 results。"""
    raw = {s: min(r) for s, r in raw_stats(PET_306, "顽皮").items()}
    state = {"pet": panel(), "food": shiny, "ate": 0}

    def recombine(pet, bag):
        state["pet"] = {**panel(**{s: with_nature(raw[s], results[state["ate"]], s) for s in FIVE}), **change}
        state["ate"] += 1
        state["food"] -= 1
        return 3

    def take(ids, n):
        state["asked"] = n
        return 0
    monkeypatch.setattr(G, "recombine", recombine)
    monkeypatch.setattr(G, "read_bag", lambda: [state["pet"]] + [panel(310, 3)] * state["food"])
    monkeypatch.setattr(G, "take_pets", take)
    patch(monkeypatch)
    return state


def test_wash_until_target(monkeypatch):
    state = wash(monkeypatch, ["固执", "平衡", "胆小"], shiny=5)
    assert G.wash(306, "顽皮", "平衡", go=True) and state["ate"] == 2


def test_wash_only_looks_without_go(monkeypatch):
    state = wash(monkeypatch, ["固执"])
    assert G.main(["wash", "306", "顽皮", "固执"]) == 0 and state["ate"] == 0
    assert G.main(["wash", "306", "顽皮", "没有这个"]) == 2


def test_wash_stops_when_food_runs_out_or_level_drops(monkeypatch):
    state = wash(monkeypatch, ["固执", "平衡"])
    assert not G.wash(306, "顽皮", "胆小", go=True) and state["asked"] == 5
    wash(monkeypatch, ["固执"], lv=99)
    with pytest.raises(G.Halt, match="lv"):
        G.wash(306, "顽皮", "固执", go=True)


# ---------- 仓库 ----------

def test_take_pets_checks_id(monkeypatch):
    """同色的要点开看序号；只取 n 只。"""
    pets, sel = [310, 214, 310, 599, 310], [None]

    def cell_id(k):
        sel[0] = k
        return pets[k]
    monkeypatch.setattr(release, "open_cat", lambda cat: True)
    monkeypatch.setattr(release, "stable_colors", lambda: [G.PET_COLORS[p] for p in pets] + [None] * (28 - len(pets)))
    monkeypatch.setattr(release, "cell_id", cell_id)
    patch(monkeypatch, click=lambda *a: pets.pop(sel[0]), wait=lambda f, to: 1, dlg=None,
          clear_dialogs=lambda **k: 1, close_storage=lambda: True)
    assert bag_two.take_pets({310}, 2) == 2 and pets == [310, 214, 599]


# ---------- 小号重配 ----------

class TestServer:
    """照指令改第一格那只的假测试服。"""
    __test__ = False

    def __init__(self, lose=()):
        self.sent, self.lose = [], set(lose)
        self.nature, self.ev = "孤独", {"atk": 9}
        self.plain = {"atk": 276, "def": 222, "satk": 226, "sdef": 220, "sp": 208, "hp": 389}

    def send(self, text, clear=0):
        self.sent.append(text)
        w = text.strip().split()
        if len(self.sent) in self.lose:
            return
        if w[:3] == ["/pet", "set", "na"]:
            self.nature = T.DATA["性格编号"][int(w[3])]
        elif w == ["/pev", "clear"]:
            self.ev = {}
        elif w[:2] == ["/pev", "add"]:
            self.ev[w[2]] = int(w[3])

    def read(self):
        ev = {s: self.ev.get(s, 0) for s in G.STATS}
        return {"id": 306, "lv": 100, "dv": 31, **T.expected(self.plain, self.nature, ev), **{"ev_" + s: n for s, n in ev.items()}}


@pytest.fixture
def server(monkeypatch):
    s = TestServer()
    monkeypatch.setenv("NIEO_SERVER", "2")
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    monkeypatch.setattr(T, "read_first", s.read)
    patch(monkeypatch, click=lambda *a: None, type_text=s.send)
    return s


def test_configure(server, monkeypatch):
    monkeypatch.setitem(ev_plan.SHEET, "306", ["顽皮", 0, 0, 4, 254, 0, 252, ""])
    assert T.goal(306) == ("顽皮", "坚硬", {"atk": 0, "satk": 0, "sp": 4, "def": 254, "sdef": 0, "hp": 252})
    assert T.configure(306)
    assert {k: server.read()[k] for k in PET_306} == PET_306        # 和真机面板一致
    assert "/pet set ab 1024\r" in server.sent
    server.lose = {len(server.sent) + 9}                            # 有一条指令丢了
    assert not T.configure(306) and T.twice(306)


def test_never_sends_outside_test_server(server, monkeypatch):
    monkeypatch.setenv("NIEO_SERVER", "3")
    assert T.main(["bag"]) == 1 and T.main(["give", "306"]) == 1 and not server.sent
    with pytest.raises(RuntimeError):
        T.send("/pev clear")
    assert T.main(["give"]) == 2


def test_give_needs_empty_bag(server, monkeypatch):
    done = []
    monkeypatch.setattr(T, "bag_ids", lambda: [])
    monkeypatch.setattr(T, "goal", lambda pid: ("固执", "会心", {}))
    monkeypatch.setattr(T, "configure", lambda pid: done.append(pid) or True)
    monkeypatch.setattr(T, "put_back", lambda slot: True)
    patch(monkeypatch, open_bag=lambda: True, clear_dialogs=lambda **k: 1)
    assert T.do_give([306, 599]) and done == [306, 599] and server.sent == ["/give pet 306\r", "/give pet 599\r"]
    monkeypatch.setattr(T, "bag_ids", lambda: [1])
    assert not T.do_give([306])

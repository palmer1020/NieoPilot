"""储存箱：福袋用到几个为止、认不出就不点、数字模板读写一致。不开游戏。"""
from types import SimpleNamespace

import numpy as np
import pytest

from pilot.modes import box_items as B
from pilot.modes import shared

BLANK = np.zeros((700, 1200, 3), np.uint8)


class Box:
    """假储存箱：fudai 个福袋都在第 1 格，每用掉一个弹单键框。"""

    def __init__(self, mp, fudai, result=True):
        self.fudai, self.result, self.kind, self.clicks = fudai, result, None, []
        for name, f in {
            "say": lambda *a: None, "save": lambda *a, **k: "shot", "grab": lambda: BLANK, "click": self.click,
            "hover": lambda *a: None, "wait": lambda f, to=0: BLANK if f(BLANK) else None,
            "dialog_kind": lambda a: self.kind, "clear_dialogs": self.clear,
        }.items():
            mp.setitem(vars(shared), name, f)
        mp.setattr(B, "time", SimpleNamespace(sleep=lambda s: None))
        mp.setattr(B, "check_stop", lambda where="": None)
        mp.setattr(B, "fudai_ready", lambda: True)
        mp.setattr(B, "_box_open", lambda a: True)
        mp.setattr(B, "open_tab", lambda tab=2: True)
        mp.setattr(B, "empty_cell", lambda a, x, y: False)
        self.xy = B.cells()[0]
        mp.setattr(B, "fudai_at", lambda a, x, y: self.fudai > 0 and (x, y) == self.xy)

    def clear(self, **k):
        self.kind = None

    def click(self, x, y):
        self.clicks.append((x, y))
        if (x, y) == self.xy and self.fudai:
            self.kind = "two2"
        elif [x, y] == B.BOX["使用确认"]["two2"] and self.kind == "two2":
            self.fudai -= 1
            self.kind = "one" if self.result else None
        elif [x, y] == B.BOX["使用取消"]["two2"]:
            self.kind = None


def test_uses_at_most_max(monkeypatch):
    box, seen = Box(monkeypatch, 6), []
    assert B.use_fudai(4, on_used=lambda: seen.append(1)) == 4
    assert box.fudai == 2 and len(seen) == 4
    assert not B.FUDAI_STATE["not_found"]


def test_runs_out_after_checking_every_tab(monkeypatch):
    Box(monkeypatch, 2)
    assert B.use_fudai(4) == 2
    assert B.FUDAI_STATE["not_found"]


def test_dry_cancels(monkeypatch):
    box = Box(monkeypatch, 2)
    assert B.use_fudai(4, dry=True) == 0
    assert box.fudai == 2 and box.kind is None


def test_unknown_result_stops(monkeypatch):
    box = Box(monkeypatch, 4, result=False)
    assert B.use_fudai(4) == 0
    assert box.fudai == 3


def test_no_template_no_click(monkeypatch):
    box = Box(monkeypatch, 4)
    monkeypatch.setattr(B, "fudai_ready", lambda: False)
    assert B.use_fudai(4) == 0 and box.clicks == []


def test_lost_box_is_not_reported_as_empty(monkeypatch):
    Box(monkeypatch, 0)
    B.FUDAI_STATE["not_found"] = False
    monkeypatch.setattr(B, "_box_open", lambda a: False)
    assert B.find_fudai() is None and not B.FUDAI_STATE["not_found"]


# ---------- 能量吸收器 ----------

def item_world(monkeypatch, n, kind="two2"):
    box = Box(monkeypatch, 0)
    state = SimpleNamespace(left=n, clicks=box.clicks)
    monkeypatch.setattr(B.os.path, "isfile", lambda p: True)
    monkeypatch.setattr(B, "open_items", lambda: True)
    monkeypatch.setattr(B, "bag_cells", lambda a: [])
    monkeypatch.setattr(B, "find_item", lambda name: (700, 200) if state.left else None)

    def click(x, y):
        box.clicks.append((x, y))
        if (x, y) == (700, 200):
            box.kind = kind
        elif [x, y] == B.BOX["使用确认"]["two2"] and box.kind:
            state.left -= 1
            box.kind = None
    monkeypatch.setitem(vars(shared), "click", click)
    return state


def test_use_all_until_gone(monkeypatch):
    s = item_world(monkeypatch, 3)
    assert B.use_all() == {"used": 3, "left": False, "err": None} and s.left == 0


def test_use_all_limit(monkeypatch):
    s = item_world(monkeypatch, 5)
    assert B.use_all(limit=2) == {"used": 2, "left": True, "err": None} and s.left == 3


def test_use_all_unknown_dialog_stops(monkeypatch):
    s = item_world(monkeypatch, 5, kind="one")
    out = B.use_all()
    assert out["used"] == 0 and out["err"] and len(s.clicks) == 1


def test_only_listed_items(monkeypatch):
    s = item_world(monkeypatch, 5)
    assert B.use_all("双倍学习力仪")["used"] == 0 and s.clicks == []


# ---------- 数字 ----------

def panel_image(counts):
    """每格右下角画上假数字：上半是亮块，下半四条横杠是数字的二进制。"""
    nat = np.full((519, B.NAT_W, 3), 210, np.uint8)
    scale = B.NAT_W / (B.PANEL[2] - B.PANEL[0])
    glyphs = np.full((10, 18, 9), 210, np.uint8)
    glyphs[:, 1:9, :7] = 255            # 每位都有的亮笔画
    for d in range(10):
        for bit in range(4):            # 下面四条横杠按二进制画出是哪个数字
            if d >> bit & 1:
                glyphs[d, 10 + 2 * bit] = 255
    for ci, n in enumerate(counts):
        x, y = B.cells()[ci]
        x0, y0 = round((x - 6 - B.PANEL[0]) * scale) - 3, round((y + 18 - B.PANEL[1]) * scale) - 6
        for k, d in enumerate(reversed(str(n) if n else "")):
            left = B.SL[k]
            part = nat[y0 + B.GR0:y0 + B.GR0 + 18, x0 + left:x0 + left + 9]
            part[:] = glyphs[int(d)][:part.shape[0], :part.shape[1], None]
    return nat


def test_digits_round_trip(tmp_path, monkeypatch):
    teach = [[(ci * 10 + r) % 100 or 0 for ci in range(12)] for r in range(10)]
    monkeypatch.setattr(B, "DIGIT_FILE", str(tmp_path / "d.npz"))
    assert B.digit_templates() is None
    B.train_digits([(panel_image(c), c) for c in teach])
    tpl = B.digit_templates()
    want = [0, 12, 27, 33, 48, 50, 61, 79, 84, 95, 16, 19]
    got = B.read_page(panel_image(want), tpl)
    assert got[1:] == want[1:]


def test_unlike_any_template_is_unsure(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "DIGIT_FILE", str(tmp_path / "d.npz"))
    B.train_digits([(panel_image([11] * 12), [11] * 12)])
    assert B.read_page(panel_image([15] * 12), B.digit_templates()) == [None] * 12


def test_read_digits_without_tesseract(monkeypatch):
    Box(monkeypatch, 0)
    monkeypatch.setattr(B, "tesseract_path", lambda: None)
    assert B.read_digits(BLANK, (0, 0, 50, 20)) is None


def test_shifted_template(tmp_path, monkeypatch):
    pytest.importorskip("cv2")
    from PIL import Image
    monkeypatch.setattr(B, "TPL_DIR", str(tmp_path))
    monkeypatch.setitem(vars(shared), "say", lambda *a: None)
    patch = np.random.default_rng(0).integers(0, 255, (12, 12, 3), np.uint8)
    Image.fromarray(patch).save(tmp_path / "t.png")
    a = BLANK.copy()
    a[305:317, 204:216] = patch
    assert B.shifted_template(a, "t.png", 200, 300, 10, 12) == (4, 5)
    assert B.shifted_template(a, "t.png", 230, 300, 10, 12) is None
    assert B.shifted_template(a, "没有.png", 200, 300) is None


def test_five_digits(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "DIGIT_FILE", str(tmp_path / "d.npz"))
    teach = [[38056] * 12, [7121] * 12, [94] * 12]
    B.train_digits([(panel_image(c), c) for c in teach])
    want = [38056, 7121, 94] * 4
    assert B.read_page(panel_image(want), B.digit_templates()) == want


def test_bright_edge_is_not_a_fifth_digit(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "DIGIT_FILE", str(tmp_path / "d.npz"))
    B.train_digits([(panel_image([7121] * 12), [7121] * 12)])
    nat = panel_image([7121] * 12)
    for x, y in B.cells():
        scale = B.NAT_W / (B.PANEL[2] - B.PANEL[0])
        x0, y0 = round((x - 6 - B.PANEL[0]) * scale) - 3, round((y + 18 - B.PANEL[1]) * scale) - 6
        nat[y0 + 11:y0 + 14, x0:x0 + 12] = 255        # 图标的亮边
    assert B.read_page(nat, B.digit_templates()) == [7121] * 12


def test_learn_keeps_earlier_pages(tmp_path, monkeypatch):
    from PIL import Image
    monkeypatch.setattr(B, "DIGIT_FILE", str(tmp_path / "d.npz"))
    monkeypatch.setattr(B, "SAMPLES", str(tmp_path))
    pages = {"a.png": [11] * 12, "b.png": [15] * 12}
    for i, (name, c) in enumerate(pages.items(), 1):
        Image.fromarray(panel_image(c)).save(tmp_path / name)
        assert B.main(["learn", name, ",".join(map(str, c))]) == 0
    assert B.read_page(panel_image([11] * 12), B.digit_templates()) == [11] * 12
    assert B.main(["learn", "a.png", "1,2"]) == 2

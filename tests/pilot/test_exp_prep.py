"""病态之前的准备：挑精灵、喂经验、换背包。"""
import pytest

from pilot.modes import exp_level as X
from pilot.modes import shared
from pilot.see.colors import PET_COLORS


@pytest.fixture(autouse=True)
def quiet(monkeypatch, tmp_path):
    for name in ("say", "save", "click", "clear_dialogs", "open_bag", "close_bag", "ensure_bag", "close_storage", "set_first", "follow_fish", "mode_start"):
        monkeypatch.setitem(vars(shared), name, lambda *a, **k: True)
    monkeypatch.setattr(X, "_state_file", lambda: str(tmp_path / "exp.json"))
    monkeypatch.setattr(X, "tesseract_path", lambda: "tesseract")
    monkeypatch.setattr(X, "check_stop", lambda where="": None)


def usable(has, n):
    """n 只颜色互不相同、能练的。"""
    out = {}
    for pid, color in PET_COLORS.items():
        if pid and (pid in X.PRIORITY) is has and color not in X.TEAM and color not in out and pid not in X.PICK["不练"] and pid not in X.release.KEEP:
            out[color] = pid
    return list(out.values())[:n]


def shelf(monkeypatch, pids, lv=16):
    monkeypatch.setattr(X.release, "open_cat", lambda cat: True)
    monkeypatch.setattr(X.release, "stable_colors", lambda: ([PET_COLORS[p] for p in pids] + [None] * 28)[:28])
    monkeypatch.setattr(X.release, "cell_id", lambda k: pids[k])
    monkeypatch.setattr(X, "storage_lv", lambda: lv)


def test_pick(monkeypatch):
    no, yes = usable(False, 1), usable(True, 4)
    yes = [p for p in yes if PET_COLORS[p] != PET_COLORS[no[0]]][:3]
    shelf(monkeypatch, [164, 599, *yes, *no])
    got = X.pick()
    assert [p["id"] for p in got] == [*yes[:2], *no] and len({p["color"] for p in got}) == 3
    shelf(monkeypatch, [*yes, *no], lv=100)
    assert X.pick() == []                       # 满级的不要
    shelf(monkeypatch, yes)
    assert X.pick() == []                       # 差一只没先手的


class Alloc:
    """按 125 万曲线长经验的一只。"""

    def __init__(self, monkeypatch, pid, lv, off=0):
        self.pid, self.lv, self.exp, self.off, self.fed = pid, lv, X.total_exp(lv), off, []
        monkeypatch.setattr(X.alloc, "open_alloc", lambda: True)
        monkeypatch.setattr(X.alloc, "close_alloc", lambda: True)
        monkeypatch.setattr(X.alloc, "feed_slot", self.feed)
        monkeypatch.setattr(X, "_row", lambda slot: self.row())

    def feed(self, slot, value, pid, replace=None):
        assert value % 10 == 0 and pid == self.pid
        self.exp += value
        while self.exp >= X.total_exp(self.lv + 1):
            self.lv += 1
        self.fed.append((self.lv, replace))
        return True

    def row(self):
        return {"slot": 4, "id": self.pid, "lv": self.lv, "need": X.total_exp(self.lv + 1) - self.exp + self.off}


def test_raise_pet(monkeypatch):
    pid = next(p for p, v in X.PRIORITY.items() if v == 33)
    a = Alloc(monkeypatch, pid, 16)
    assert X.raise_pet(a.row()) and a.fed == [(17, None), (32, None), (33, 0)]      # 先手那一级换进第 1 格
    a = Alloc(monkeypatch, pid, 32)
    assert X.raise_pet(a.row()) and a.fed == [(33, 0)]
    a = Alloc(monkeypatch, usable(False, 1)[0], 16)
    assert X.raise_pet(a.row()) and a.fed == [(17, None)]                            # 没先手的只升 1 级


def test_other_curve_stops(monkeypatch):
    a = Alloc(monkeypatch, next(p for p, v in X.PRIORITY.items() if v == 33), 16)
    row = a.row()
    a.off = 300
    assert not X.raise_pet(row) and len(a.fed) == 1


def bag(monkeypatch, ids):
    log = {"back": [], "take": []}
    monkeypatch.setattr(X, "read_bag", lambda: [{"slot": i, "id": p} for i, p in enumerate(ids, 1)])
    monkeypatch.setattr(X.bag_two, "put_back", lambda slot: log["back"].append(ids[slot - 1]) or True)
    monkeypatch.setitem(vars(shared), "take_team", lambda t: log["take"].extend(t) or True)
    return log


def test_swap_touches_only_the_difference(monkeypatch):
    log = bag(monkeypatch, [832, 599, 1459, 475, 166, 729])
    assert X._swap(X.TEAM_IDS) and log == {"back": [729, 1459, 832], "take": []}
    log = bag(monkeypatch, [599, 475, 166, 366, 4, 34])
    monkeypatch.setenv("NIEO_INSTANCE", "main")
    assert X.restore() and log == {"back": [34, 4, 366], "take": [832, 1459, 729]}
    log = bag(monkeypatch, [832, None])
    assert not X._swap(X.TEAM_IDS) and log == {"back": [], "take": []}


def test_default_only_looks(monkeypatch):
    monkeypatch.setattr(X, "_swap", lambda keep: pytest.fail("只看的时候动了背包"))
    monkeypatch.setattr(X, "pick", lambda: [{"id": 4}])
    assert X.prep(False)
    monkeypatch.setattr(X, "pick", lambda: [])
    assert not X.prep(False)


def test_pick_says_when_numbers_cannot_be_read(monkeypatch):
    monkeypatch.setattr(X, "tesseract_path", lambda: None)
    monkeypatch.setattr(X.release, "open_cat", lambda cat: pytest.fail("读不了数字还去开仓库"))
    assert X.pick() == []


def test_collect_only_once(monkeypatch):
    clicks = []
    monkeypatch.setitem(vars(shared), "click", lambda *xy, **k: clicks.append(xy))
    monkeypatch.setattr(X, "storage_lv", lambda: 16)
    monkeypatch.setattr(X.release, "read_twice", lambda f: 366)
    assert X._collect_if_low(366, new=False) and not clicks
    assert X._collect_if_low(366, new=True) and X.load_state()["elite"] == [366] and clicks == [tuple(X.PICK["精英收藏"])]

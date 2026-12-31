"""扭蛋：不点 100 连、扭完/变慢/卡住各自怎么停、整条链的顺序和开关。不开游戏。"""
import json
import os
from types import SimpleNamespace

import numpy as np
import pytest

from pilot.modes import box_items, dailies, gacha, release, shared, weekly
from pilot.modes.gacha import G


class Machine:
    """假扭蛋机：按 gacha.json 的颜色画面板，点把手扣牌、出结果框。"""

    def __init__(self, mp, tmp_path, cards=50, pull_s=1.0, stuck=False):
        self.cards, self.pull_s, self.stuck = cards, pull_s, stuck
        self.open, self.ten, self.result, self.now, self.clicks, self.refreshed = False, False, None, 0.0, [], 0
        for name, f in {
            "say": lambda *a: None, "save": lambda *a, **k: "shot", "grab": self.draw, "click": self.click,
            "wait": self.wait, "last_map": lambda: 103, "reconnect": self.reconnect, "mode_start": lambda: True,
            "goto_planet": lambda *a: True, "close_storage": lambda: True,
            "reader": lambda: SimpleNamespace(wait=lambda f, to: None),
        }.items():
            mp.setitem(vars(shared), name, f)
        mp.setattr(box_items, "read_digits", lambda a, box, raw=False: self.cards)
        mp.setattr(gacha, "time", SimpleNamespace(time=lambda: self.now, sleep=self.sleep, strftime=lambda f: "t"))
        mp.setattr(gacha, "check_stop", lambda where="": None)
        mp.setattr(gacha, "LOGS_DIR", str(tmp_path))
        mp.setattr(gacha, "SKIP_BUY_ONCE", str(tmp_path / "skip.flag"))
        mp.delenv("NIEO_INSTANCE", raising=False)
        mp.delenv("NIEO_NO_RELEASE", raising=False)
        mp.setitem(release.DATA, "大号可以放生", True)

    def sleep(self, s):
        self.now += s

    def reconnect(self):
        self.refreshed += 1
        self.open = self.ten = False
        self.result = None
        return True

    def draw(self):
        a = np.zeros((700, 1200, 3), int)

        def paint(key):
            x0, y0, x1, y1 = G[key]["box"]
            a[y0:y1, x0:x1] = G[key]["rgb"]

        paint("招牌")
        if self.open:
            paint("百连")
            paint("十连选中" if self.ten else "十连没选")
            if self.ten:
                paint("把手可扭")
        if self.result:
            paint(self.result)
        return a

    def wait(self, f, to=0):
        self.now += 0.05
        return self.draw() if f(self.draw()) else None

    def click(self, x, y):
        self.clicks.append((x, y))
        if [x, y] == G["扭蛋机"]:
            self.open = True
        elif [x, y] == G["十连"]:
            self.ten = True
        elif [x, y] == G["关闭"]:
            self.open = False
        elif [x, y] in (G["结果确认"], G["精灵确认"]):
            self.result = None
        elif [x, y] == G["把手"] and self.ten and self.cards >= 10 and not self.stuck:
            self.now += self.pull_s
            self.cards -= 10
            self.result = "精灵框" if self.cards % 20 else "结果框"

    @property
    def pulls(self):
        return self.clicks.count(tuple(G["把手"]))


@pytest.fixture
def machine(monkeypatch, tmp_path):
    return lambda **k: Machine(monkeypatch, tmp_path, **k)


def test_pulls_until_cards_run_out(machine, tmp_path):
    m = machine(cards=57)
    assert gacha.run() is True
    assert (m.cards, m.pulls, gacha.LAST["reason"]) == (7, 5, "end")
    rows = next((tmp_path / "gacha").iterdir()).read_text(encoding="utf-8-sig").splitlines()
    assert len(rows) == 6


def test_never_clicks_hundred(machine):
    m = machine(cards=200)
    gacha.run()
    x0, y0, x1, y1 = G["百连"]["box"]
    assert not [c for c in m.clicks if x0 - 10 <= c[0] <= x1 + 10 and y0 - 10 <= c[1] <= y1 + 10]


def test_max_pulls(machine):
    m = machine(cards=1000)
    assert gacha.run(max_pulls=3) is True
    assert m.pulls == 3 and not m.open


def test_too_few_cards_pulls_nothing(machine):
    m = machine(cards=9)
    assert gacha.run() is False
    assert m.pulls == 0 and gacha.LAST["reason"] == "end"


def test_slow_refreshes_and_goes_on(machine):
    m = machine(cards=400, pull_s=G["变慢秒数"] + 1)
    assert gacha.run() is True
    assert m.cards == 0 and m.refreshed == 3        # 40 下，每 16 下刷一次


def test_dead_handle_does_not_refresh_forever(machine):
    m = machine(cards=400, stuck=True)
    assert gacha.run() is False
    assert gacha.LAST["reason"] == "stuck" and m.refreshed == 2


def test_unknown_panel_is_not_clicked(machine, monkeypatch):
    m = machine()
    monkeypatch.setattr(gacha, "ten_ready", lambda a: False)
    monkeypatch.setattr(gacha, "ten_selected", lambda a: False)
    assert gacha.run() is False
    assert tuple(G["十连"]) not in m.clicks and m.pulls == 0


def test_look_does_not_select_or_pull(machine):
    m = machine(cards=1234)
    assert gacha.look() == {"面板": True, "10连": "没选", "牌": 1234}
    assert set(m.clicks) == {tuple(G["扭蛋机"]), tuple(G["关闭"])}


# ---------- 整条链 ----------

@pytest.fixture
def chain(machine, monkeypatch, tmp_path):
    machine()
    calls, beans = [], iter([100, 300, 900, 1000])
    monkeypatch.setattr(dailies, "read_box_beans", lambda: (next(beans), "b.png"))
    monkeypatch.setattr(dailies, "scan_invincible_capsule", lambda: (False, "c.png"))
    monkeypatch.setitem(release.LAST, "problem", None)
    monkeypatch.setattr(release, "run_all", lambda dry, refresh, cats: calls.append(("放生", dry, tuple(cats))) or {})
    monkeypatch.setattr(release, "run_cat", lambda cat, dry: calls.append(("放生", dry, cat)) or 5)
    niers = iter([3, 8])
    monkeypatch.setattr(release, "count_color", lambda cat, color: next(niers))
    monkeypatch.setattr(weekly, "lab_read_beans", lambda: 9000)
    monkeypatch.setattr(weekly, "lab_buy_cards", lambda n: calls.append(("买", n)) or n)

    def pull(**k):
        calls.append(("扭",))
        gacha.LAST.update(done=10, reason="end")
        return True
    monkeypatch.setattr(gacha, "run", pull)
    return calls


def test_chain_order_and_income(chain, tmp_path):
    out = gacha.release_buy_gacha()
    assert [c[0] for c in chain] == ["放生", "买", "扭", "放生"]
    assert "暗影系" not in chain[0][2] and chain[-1] == ("放生", False, "暗影系")
    assert chain[1] == ("买", 4500) and out["扭蛋"]
    before, after = map(json.loads, open(tmp_path / "gacha_records.jsonl", encoding="utf-8"))
    assert before["放生得豆"] == 200 and before["赛尔豆约"] == 9000 * weekly.CARD_PRICE
    assert (after["扭出豆"], after["暗影系得豆"], after["闪光尼尔增加"]) == (600, 100, 5)


def test_chain_without_release_still_buys_and_pulls(chain, monkeypatch):
    monkeypatch.setenv("NIEO_NO_RELEASE", "1")
    gacha.release_buy_gacha(target=20)
    assert chain == [("买", 20), ("扭",)]


def test_skip_flag_used_once(chain, tmp_path):
    (tmp_path / "skip.flag").write_text("")
    gacha.release_buy_gacha(release=False)
    assert chain == [("扭",)] and not os.path.exists(tmp_path / "skip.flag")


def test_chain_stops_when_release_has_problem(chain, monkeypatch):
    monkeypatch.setattr(release, "run_all", lambda **k: release.LAST.update(problem="读不出") or {})
    out = gacha.release_buy_gacha()
    assert "停下" in out and chain == []


def test_beans_unread_buys_nothing(chain, monkeypatch):
    monkeypatch.setattr(weekly, "lab_read_beans", lambda: None)
    gacha.release_buy_gacha(release=False)
    assert chain == [("扭",)]


def test_flag_kept_for_retry_then_dropped(monkeypatch, tmp_path):
    """没扭成先留着标记，连着 3 次就删，免得野外模式一直来回跑。"""
    Machine(monkeypatch, tmp_path)
    flag = tmp_path / "gacha_flag.json"
    flag.write_text('{"reason": "黄胶囊用完"}', encoding="utf-8")
    monkeypatch.setattr(gacha, "_chain", lambda **k: {"扭蛋": False})
    gacha.release_buy_gacha()
    gacha.release_buy_gacha()
    assert flag.exists()
    gacha.release_buy_gacha()
    assert not flag.exists()


def test_flag_kept_when_stopped(monkeypatch, tmp_path):
    Machine(monkeypatch, tmp_path)
    flag = tmp_path / "gacha_flag.json"
    flag.write_text("{}", encoding="utf-8")

    def stop(**k):
        raise gacha.Stopped("停")
    monkeypatch.setattr(gacha, "_chain", stop)
    with pytest.raises(gacha.Stopped):
        gacha.release_buy_gacha()
    assert flag.read_text(encoding="utf-8") == "{}"

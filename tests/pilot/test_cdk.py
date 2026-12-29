"""兑换码：查重、哪些不用再试、没试成不记录。码都是编的。"""
import types

import numpy as np
import pytest

from pilot.modes import cdk, shared


@pytest.fixture
def s(monkeypatch, tmp_path):
    monkeypatch.setattr(cdk, "STATE", str(tmp_path / "s.json"))
    monkeypatch.setattr(cdk, "instance", lambda: "main")
    monkeypatch.setattr(cdk, "check_stop", lambda *a: None)
    monkeypatch.delenv("NIEO_SERVER", raising=False)
    s = types.SimpleNamespace(tried=[], results={}, opened=0)

    def submit(code):
        s.tried.append(code)
        return s.results.get(code, ("ok", "领到了"))

    def open_input():
        s.opened += 1
        return True

    monkeypatch.setattr(cdk, "submit", submit)
    monkeypatch.setattr(cdk, "open_input", open_input)
    for name, f in {"say": lambda *a: None, "grab": lambda: np.zeros((700, 1200, 3), int),
                    "match": lambda *a: False, "tpl": lambda n: None, "save": lambda *a: "shot.png"}.items():
        monkeypatch.setitem(vars(shared), name, f)
    return s


def test_lookalike_codes_are_one(s):
    assert cdk.add_codes(["FAKE-1O"]) == ["FAKE-1O"]
    assert cdk.add_codes(["fake -I0", "", "FAKE-2"]) == ["FAKE-2"]


def test_nothing_new_does_not_enter_room(s):
    assert cdk.a_cdk() and s.opened == 0


def test_newest_first_and_stop_when_claimed(s):
    cdk.add_codes(["A", "B", "C", "D"])
    s.results["C"] = ("bad", "礼物已领完")
    assert cdk.a_cdk()
    assert s.tried == ["D", "C"]
    assert cdk.pending() == []
    assert cdk.pending("other") == ["A", "B", "C", "D"]     # 别的号还没领过


def test_dead_code_is_dead_for_everyone(s):
    cdk.add_codes(["A", "B"])
    s.results["B"] = ("bad", "密码不存在")
    cdk.a_cdk()
    assert s.tried == ["B", "A"]                # 假码不代表更早的也不行
    assert cdk.pending("other") == ["A"]


def test_test_server_result_does_not_kill_code(s, monkeypatch):
    monkeypatch.setenv("NIEO_SERVER", "2")
    cdk.add_codes(["A"])
    s.results["A"] = ("bad", "密码不存在")
    cdk.a_cdk()
    assert cdk.pending("other") == ["A"]


def test_not_really_tried_is_not_recorded(s):
    cdk.add_codes(["A", "B"])
    s.results["B"] = ("none", "没出结果框")
    assert not cdk.a_cdk()
    assert s.tried == ["B"] and cdk.pending() == ["A", "B"]


def test_named_codes_are_all_tried(s):
    s.results.update(X=("bad", "礼物已领完"))
    assert cdk.a_cdk(["X", "Y"]) and s.tried == ["X", "Y"]


def test_classify(s, monkeypatch):
    a = np.full((700, 1200, 3), 255, int)
    assert cdk.classify(a) == ("unknown", "shot.png")
    tpls = {"cdk_礼物已领完.png": np.full((40, 340, 3), 200, int), "cdk_密码太短.png": np.full((40, 340, 3), 252, int)}
    monkeypatch.setitem(vars(shared), "tpl", tpls.get)
    assert cdk.classify(a) == ("bad", "密码太短")
    a[330:340, 500:520] = (255, 0, 0)           # 奖励名是红字
    assert cdk.classify(a)[0] == "ok"

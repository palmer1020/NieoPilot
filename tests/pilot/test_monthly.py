"""每月附加项：从哪天开始、做成就不再做、失败还要再试、按尼尔日分月。"""
import datetime as dt
import os

import pytest

from pilot.modes import monthly


@pytest.fixture(autouse=True)
def _dir(monkeypatch, tmp_path):
    monkeypatch.setattr(monthly, "DIR", str(tmp_path))
    monkeypatch.setattr(monthly, "instance", lambda: "main")


def test_bee_waits_for_day_28():
    assert not monthly.due("bee", dt.date(2026, 2, 27))
    assert monthly.due("bee", dt.date(2026, 2, 28))
    assert monthly.due("capsule", dt.date(2026, 2, 1))


def test_done_until_next_month():
    monthly.note_ok("capsule", d=dt.date(2026, 3, 1))
    assert not monthly.due("capsule", dt.date(2026, 3, 31))
    assert monthly.due("renew", dt.date(2026, 3, 31))
    assert monthly.due("capsule", dt.date(2026, 4, 1))


def test_fail_keeps_it_due_and_keeps_reasons():
    d = dt.date(2026, 3, 1)
    monthly.note_fail("capsule", "没看到面板", d)
    monthly.note_fail("capsule", "没到地图", d)
    assert monthly.due("capsule", d)
    assert len(monthly.load(d)["capsule_fails"]) == 2


def test_accounts_do_not_share_records(monkeypatch):
    d = dt.date(2026, 3, 1)
    monthly.mark("capsule", d=d)
    monkeypatch.setattr(monthly, "instance", lambda: "other")
    assert monthly.due("capsule", d)


def test_default_day_is_nier_day(monkeypatch):
    # 4 月 1 日 03:00 还算 3 月 31 日
    monkeypatch.setattr(monthly, "nier_day", lambda: dt.date(2026, 3, 31))
    monthly.mark("renew")
    assert not monthly.due("renew", dt.date(2026, 3, 31))
    assert monthly.due("renew", dt.date(2026, 4, 1))


def test_broken_file_is_kept_aside(tmp_path):
    p = tmp_path / "x.json"
    p.write_text("{坏", encoding="utf-8")
    assert monthly.read_json(str(p)) == {}
    assert os.path.exists(str(p) + ".bad")

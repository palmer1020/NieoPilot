import datetime as dt

import pytest

from pilot.base import clock, config, stop


def bj(*args):
    return dt.datetime(*args, tzinfo=clock.BEIJING)


def test_nier_day_changes_at_six():
    assert clock.nier_day(bj(2026, 12, 29, 5, 59)) == dt.date(2026, 12, 28)
    assert clock.nier_day(bj(2026, 12, 29, 6, 0)) == dt.date(2026, 12, 29)
    assert clock.last_six_am(bj(2026, 12, 29, 5, 59)) == bj(2026, 12, 28, 6)


def test_nier_day_from_other_timezone():
    utc = dt.datetime(2026, 12, 28, 22, 0, tzinfo=dt.timezone.utc)
    assert clock.nier_day(utc) == dt.date(2026, 12, 29)


def test_stop_only_affects_own_instance(tmp_path, monkeypatch):
    monkeypatch.setattr(stop, "ROOT", str(tmp_path))
    monkeypatch.setenv("NIEO_INSTANCE", "alt")
    (tmp_path / "STOP_NIEO").touch()
    stop.check_stop()
    (tmp_path / "STOP_NIEO_alt").touch()
    with pytest.raises(stop.Stopped):
        stop.check_stop("对战")


def test_soft_stop_does_not_raise(tmp_path, monkeypatch):
    monkeypatch.setattr(stop, "ROOT", str(tmp_path))
    monkeypatch.delenv("NIEO_INSTANCE", raising=False)
    (tmp_path / "SOFT_STOP_main").touch()
    assert stop.soft_stop_requested()
    stop.check_stop()


def test_game_path_order(tmp_path):
    a, b = tmp_path / "a.exe", tmp_path / "b.exe"
    a.touch()
    b.touch()
    assert config.game_path({"game_path": str(b)}, {"NIEO_GAME_PATH": str(a)}) == str(a)
    assert config.game_path({"game_path": str(b)}, {}) == str(b)
    with pytest.raises(FileNotFoundError):
        config.game_path({}, {})

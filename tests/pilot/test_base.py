import datetime as dt
import os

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


def test_one_nieo_folder_decides_every_game_path(tmp_path, monkeypatch):
    def install(folder):
        (folder / "NieoGame").mkdir(parents=True)
        (folder / "NieoGame" / "Nieo.exe").touch()
        return str(folder)

    chosen, around = install(tmp_path / "自选"), install(tmp_path / "放Pilot的")
    usual = install(tmp_path / "Programs" / "nieo")
    env, inside = {"LOCALAPPDATA": str(tmp_path)}, os.path.join(around, "NieoPilot")
    assert config.nieo_dir({"nieo": chosen}, env, inside) == chosen
    assert config.nieo_dir({}, env, inside) == around
    assert config.nieo_dir({}, env, str(tmp_path / "别处" / "NieoPilot")) == usual
    with pytest.raises(FileNotFoundError, match="写错"):        # 写了就只认它，不悄悄换成别的游戏
        config.nieo_dir({"nieo": str(tmp_path / "写错")}, env, inside)

    monkeypatch.setattr(config, "load_local", lambda: {"nieo": chosen})
    assert config.game_path() == os.path.join(chosen, "NieoGame", "Nieo.exe")
    assert config.resource_dir() == os.path.join(chosen, "NieoGame", "NieoData", "resource")


def test_picked_folder_is_saved_and_the_rest_of_local_json_stays(tmp_path, monkeypatch):
    game = tmp_path / "nieo" / "NieoGame"
    game.mkdir(parents=True)
    (game / "Nieo.exe").touch()
    local = tmp_path / "local.json"
    local.write_text('{"screens": {}}', encoding="utf-8")
    monkeypatch.setattr(config, "LOCAL_FILE", str(local))
    with pytest.raises(FileNotFoundError):
        config.save_nieo_dir(str(tmp_path))
    assert config.load_local(str(local)) == {"screens": {}}
    for picked in (game, tmp_path / "nieo"):
        assert config.save_nieo_dir(str(picked)) == str(tmp_path / "nieo")
    assert config.load_local(str(local)) == {"screens": {}, "nieo": str(tmp_path / "nieo")}

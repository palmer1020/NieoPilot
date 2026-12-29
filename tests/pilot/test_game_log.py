"""游戏日志：认行、换文件、等待。"""
import threading
import time

import pytest

from pilot.base import log_lines
from pilot.base.game_log import GameLog

MAP = "2026-12-16T09:00:00.1Z  INFO avm_trace: [URL] resource/map/{}.swf?abc - abc\n"
LOGIN = "2026-12-16T09:00:00.1Z  INFO avm_trace: [URL] login/Login.swf\n"


@pytest.fixture
def followed(tmp_path):
    """一个正在跟读的日志，current[0] 是「本号现在的日志文件」。"""
    current = [tmp_path / "log-1.log"]
    current[0].write_text(MAP.format(10) + MAP.format(11), encoding="utf-8")
    game_log = GameLog(lambda: str(current[0]) if current[0] else None, poll_s=0.01)
    game_log.start()
    assert until(lambda: game_log.path)
    yield game_log, current
    game_log.stop()


def until(check, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


def append(path, text):
    with open(path, "a", encoding="utf-8", newline="") as f:
        f.write(text)


def test_log_lines():
    assert log_lines.first_map_id_in_line(MAP.format(320)) == 320
    assert log_lines.first_map_id_in_line("ERROR 本机没有 resource/map/sound/1.mp3") is None
    assert log_lines.sound_id("ERROR nieo_ruffle::guard: 本机没有 resource/pet/sound/27.mp3 (C:\\x)") == 27
    assert log_lines.login_uid("INFO nieo_uid: logged in as 100001") == "100001"
    assert log_lines.line_has_login_swf(LOGIN) and not log_lines.line_has_login_swf(MAP.format(1))
    assert log_lines.clean(b"\x1b[32mINFO\x1b[0m hi\r\n") == "INFO hi"


def test_old_lines_are_not_replayed_but_last_map_is_known(followed):
    game_log, _ = followed
    assert game_log.last_map == 11
    assert not game_log._rows


def test_readers_are_independent(followed):
    game_log, current = followed
    a, b = game_log.reader(), game_log.reader()
    append(current[0], MAP.format(54) + MAP.format(55))
    assert until(lambda: game_log.last_map == 55)
    assert a.poll_map() == 55 and a.poll_map() is None
    assert a.time > 0
    assert len(b.lines()) == 2 and b.lines() == []


def test_half_written_line_waits_for_the_rest(followed):
    game_log, current = followed
    reader = game_log.reader()
    append(current[0], "avm_trace: [URL] resource/map/3")
    time.sleep(0.1)
    assert reader.lines() == []
    append(current[0], "20.swf - 1\n")
    assert reader.wait_map(timeout_s=3) == 320


def test_wait_map_skips_other_maps_and_keeps_later_lines(followed):
    game_log, current = followed
    reader = game_log.reader()
    threading.Timer(0.05, append, (current[0], MAP.format(1) + MAP.format(322) + MAP.format(5))).start()
    assert reader.wait_map(322, timeout_s=3) == 322
    assert reader.wait_map(timeout_s=3) == 5
    assert reader.wait_map(timeout_s=0.05) is None


def test_restart_switches_to_the_new_file(followed, tmp_path):
    game_log, current = followed
    reader, before = game_log.reader(), time.time()
    new = tmp_path / "log-2.log"
    new.write_text(LOGIN + MAP.format(7), encoding="utf-8")
    current[0] = new
    assert game_log.wait_new_file(before, 3)
    assert reader.wait_map(timeout_s=3) == 7


def test_login_page_clears_last_map(followed):
    game_log, current = followed
    append(current[0], LOGIN)
    assert until(lambda: game_log.last_map is None)


def test_keeps_reading_when_own_log_is_not_found_for_a_moment(followed):
    game_log, current = followed
    path, current[0] = current[0], None
    time.sleep(0.6)
    reader = game_log.reader()
    append(path, MAP.format(9))
    assert reader.wait_map(timeout_s=3) == 9


def test_error_does_not_replay_old_lines(followed):
    game_log, current = followed
    append(current[0], MAP.format(8))
    assert until(lambda: game_log.last_map == 8)
    reader = game_log.reader()
    game_log._note_map = lambda line: 1 / 0
    append(current[0], MAP.format(20))
    time.sleep(0.1)
    del game_log._note_map
    append(current[0], MAP.format(21))
    assert reader.wait_map(timeout_s=4) == 21


def test_current_map_is_known_as_soon_as_start_returns(tmp_path):
    path = tmp_path / "log-1.log"
    path.write_text(MAP.format(10), encoding="utf-8")
    game_log = GameLog(lambda: str(path), poll_s=0.01)
    game_log.start()
    try:
        assert game_log.last_map == 10
    finally:
        game_log.stop()

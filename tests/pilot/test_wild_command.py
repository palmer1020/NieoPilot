"""野外命令：没开游戏时只说一句话。"""
import pytest

from pilot.act import screen
from pilot.base.capture import CaptureError
from pilot.run import wild


@pytest.mark.parametrize("argv", [["look"], ["fight"], ["escape"], ["rare", "320", "--no-prepare"], ["nieo", "10", "--no-prepare"], ["spots", "43"]])
def test_no_game_window(argv, monkeypatch, game):
    def grab():
        raise CaptureError("游戏窗口不在了")

    monkeypatch.setattr(screen, "grab", grab)
    with pytest.raises(SystemExit) as e:
        wild.main(argv)
    assert str(e.value).startswith("游戏窗口不在了。")


def test_map_number_needed():
    with pytest.raises(SystemExit) as e:
        wild.main(["rare"])
    assert e.value.code == 2

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import pytest  # noqa: E402


@pytest.fixture
def game(monkeypatch, tmp_path):
    from pilot.act import bag, login, screen
    from pilot.base import stop
    from tests.pilot.fake_game import FakeGame

    g = FakeGame()
    monkeypatch.setattr(screen, "_game", g)
    monkeypatch.setattr(screen, "SHOT_DIR", str(tmp_path / "shots"))
    for module in (stop, bag, login):
        monkeypatch.setattr(module, "ROOT", str(tmp_path))
    monkeypatch.setattr(login, "_swf_looked", True)
    monkeypatch.delenv("NIEO_INSTANCE", raising=False)
    monkeypatch.delenv("NIEO_SERVER", raising=False)
    return g

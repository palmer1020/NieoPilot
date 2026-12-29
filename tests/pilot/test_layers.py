"""新代码不许引用旧代码，下层不许引用上层。"""
import ast
from pathlib import Path

import pytest

PILOT = Path(__file__).resolve().parents[2] / "pilot"
LAYERS = ["base", "see", "act", "battle", "modes", "run"]
LEGACY = {"core", "gui", "swf", "tools", "config", "main"}


def imported(source: str) -> set:
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "请写完整的引用路径，不用相对引用"
            names.add(node.module)
            names |= {f"{node.module}.{a.name}" for a in node.names}
    return names


def problems(layer: str, source: str) -> list:
    bad = []
    for name in imported(source):
        parts = name.split(".")
        if parts[0] in LEGACY:
            bad.append(f"引用了旧代码 {name}")
        elif parts[0] == "pilot" and len(parts) > 1 and parts[1] in LAYERS:
            if LAYERS.index(parts[1]) > LAYERS.index(layer):
                bad.append(f"{layer} 引用了上层 {name}")
    return bad


@pytest.mark.parametrize("path", sorted(PILOT.rglob("*.py")), ids=lambda p: str(p.relative_to(PILOT)))
def test_imports(path):
    layer = path.relative_to(PILOT).parts[0]
    if layer in LAYERS:
        assert problems(layer, path.read_text(encoding="utf-8")) == []


def test_checker_catches_violations():
    assert problems("modes", "from core.utils import window_manager")
    assert problems("base", "from pilot.modes import daily")
    assert problems("base", "from pilot import modes")
    assert not problems("modes", "from pilot.base import clock")

import ast
import unittest
from pathlib import Path

from core.dar_route_runner import DarRouteRunner


class NieoScanTimeoutTests(unittest.TestCase):
    def test_builtin_nieo_waits_fifteen_seconds_before_reconnect(self):
        self.assertEqual(
            DarRouteRunner.NIEO_SCAN_NO_CHANGE_RECONNECT_SEC,
            15.0,
        )

    def test_pure_energy_scan_timeout_is_unchanged(self):
        self.assertEqual(
            DarRouteRunner.PURE_ENERGY_SCAN_NO_CHANGE_RECONNECT_SEC,
            10.0,
        )

    def test_confirmed_battle_after_petitem_timeout_is_not_skipped(self):
        source_path = Path(__file__).parents[1] / "core" / "dar_route_runner.py"
        tree = ast.parse(source_path.read_text(encoding="utf-8-sig"))
        target = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == "_handle_battle_trigger"
        )
        timeout_guard = next(
            node
            for node in ast.walk(target)
            if isinstance(node, ast.If)
            and isinstance(node.test, ast.UnaryOp)
            and isinstance(node.test.op, ast.Not)
            and isinstance(node.test.operand, ast.Name)
            and node.test.operand.id == "in_battle"
        )
        skip_return = next(
            node
            for node in ast.walk(timeout_guard)
            if isinstance(node, ast.Return)
            and isinstance(node.value, ast.Constant)
            and node.value.value == "skipped"
        )
        confirmed_guard = next(
            node
            for node in ast.walk(target)
            if isinstance(node, ast.If)
            and isinstance(node.test, ast.Name)
            and node.test.id == "in_battle"
            and node.lineno > timeout_guard.lineno
        )

        self.assertLess(timeout_guard.lineno, skip_return.lineno)
        self.assertLess(skip_return.lineno, confirmed_guard.lineno)


if __name__ == "__main__":
    unittest.main()

import ast
import unittest
from pathlib import Path

from core.dar_route_runner import DarRouteRunner


class RareSwitchStateResetTests(unittest.TestCase):
    def test_reset_clears_all_per_battle_rare_state(self):
        runner = DarRouteRunner.__new__(DarRouteRunner)
        runner._last_skill1_round_rare = 8
        runner._skill1_count_rare = 3
        runner._next_round_use_skill1_rare = True
        runner._skill1_cycle_phase = "second_detect"
        runner._rare_capture_phase = "cyan"
        runner._rare_cyan_skill2_left = 2
        runner._rare_cyan_skill1_count = 4
        runner._pickmode_battle_on_jita = True
        runner._rare_switch_failed_capsule_only = True

        runner._reset_rare_battle_transient_state()

        self.assertIsNone(runner._last_skill1_round_rare)
        self.assertEqual(runner._skill1_count_rare, 0)
        self.assertFalse(runner._next_round_use_skill1_rare)
        self.assertIsNone(runner._skill1_cycle_phase)
        self.assertEqual(runner._rare_capture_phase, "purple")
        self.assertEqual(runner._rare_cyan_skill2_left, 0)
        self.assertEqual(runner._rare_cyan_skill1_count, 0)
        self.assertFalse(runner._pickmode_battle_on_jita)
        self.assertFalse(runner._rare_switch_failed_capsule_only)

    def test_battle_trigger_resets_state_before_stage_two(self):
        source_path = Path(__file__).parents[1] / "core" / "dar_route_runner.py"
        tree = ast.parse(source_path.read_text(encoding="utf-8-sig"))
        target = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == "_handle_battle_trigger"
        )
        reset_call = next(
            node
            for node in ast.walk(target)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "_reset_rare_battle_transient_state"
        )
        stage_two_call = next(
            node
            for node in ast.walk(target)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "stage2_calibration_and_petitem"
        )

        self.assertLess(reset_call.lineno, stage_two_call.lineno)


if __name__ == "__main__":
    unittest.main()

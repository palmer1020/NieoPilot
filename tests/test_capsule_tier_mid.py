import unittest
from types import SimpleNamespace

from core.dar_route_runner import DarRouteRunner
from gui.dashboard import Dashboard


class _Framework:
    _capsule_cycle_tiers_override = ("mid",)


class _Combo:
    def currentData(self):
        return "mid"


class CapsuleTierMidTests(unittest.TestCase):
    def test_dashboard_emits_mid_only_selection(self):
        dashboard = SimpleNamespace(combo_cap_tier=_Combo())

        self.assertEqual(
            Dashboard._capsule_task_kv(dashboard),
            {"non_mantis_capsule_tier": "mid"},
        )

    def test_mid_only_selection_reaches_battle_override(self):
        runner = DarRouteRunner.__new__(DarRouteRunner)

        runner.set_non_mantis_capsule_tier("mid")

        self.assertEqual(runner._non_mantis_capsule_tier, "mid")
        self.assertEqual(runner._capsule_cycle_tiers_for_current_battle(), ("mid",))

    def test_mid_only_has_explicit_log_mode(self):
        runner = DarRouteRunner.__new__(DarRouteRunner)
        runner._unified_framework = _Framework()

        self.assertEqual(runner._capsule_cycle_log_fields(), ("mid_only", "mid"))


if __name__ == "__main__":
    unittest.main()

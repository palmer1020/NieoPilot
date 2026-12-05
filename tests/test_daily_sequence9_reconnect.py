import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core.daily_runner import DailyRunner


class DailySequence9ReconnectTests(unittest.TestCase):
    def test_reconnect_preflight_refreshes_follows_pet_one_and_reaches_map102(self):
        calls = []

        class FakeDarRunner:
            def run_refresh_login_until_map(
                self, use_foreground, stop_event, *, include_base_and_map_gate
            ):
                calls.append(("refresh", use_foreground, include_base_and_map_gate))
                return True

            def _pre_daily_follow_pet_one_after_daily_six_pets(
                self, use_foreground, stop_event, *, log_tag
            ):
                calls.append(("follow_pet_one", use_foreground, log_tag))
                return True

        runner = DailyRunner(
            SimpleNamespace(dar_route_runner=FakeDarRunner(), stop_current=False)
        )
        runner._new_daily_click_map_then_delay = (
            lambda _regions, use_foreground, *, log_tag: calls.append(
                ("open_map", use_foreground, log_tag)
            )
            or True
        )
        runner._click_region_safe = (
            lambda _regions, key, use_foreground: calls.append(
                ("click", key, use_foreground)
            )
            or True
        )
        runner._wait_map_npc_then_delay = (
            lambda map_id, *, log_tag: calls.append(("wait_map", map_id, log_tag))
            or True
        )

        self.assertTrue(
            runner._new_daily_sequence9_reconnect_to_map102(
                object(), False, log_tag="test"
            )
        )
        self.assertEqual(
            [item[0] for item in calls],
            ["refresh", "follow_pet_one", "open_map", "click", "wait_map"],
        )
        self.assertEqual(calls[0], ("refresh", False, True))
        self.assertEqual(calls[3][1], "日常.90太空站")
        self.assertEqual(calls[4][1], 102)

    def test_every_sequence9_start_step_runs_reconnect_preflight(self):
        calls = []
        regions = SimpleNamespace(get=lambda _key: object())
        runner = DailyRunner(SimpleNamespace(regions=regions, stop_current=False))
        runner.script_dir = "."
        runner._new_daily_sequence9_reconnect_to_map102 = (
            lambda _regions, use_foreground, *, log_tag: calls.append(
                ("preflight", use_foreground, log_tag)
            )
            or True
        )
        runner._new_daily_gap_before_step = lambda *_args: True
        runner.run_single_script = (
            lambda name, *, bg_mode: calls.append(("script", name, bg_mode)) or True
        )
        runner.run_hero_tower = (
            lambda **kwargs: calls.append(("tower", kwargs["times"])) or True
        )

        with patch("core.daily_runner.window_manager.find_window", return_value=True), patch(
            "core.daily_runner.os.path.isfile", return_value=True
        ):
            self.assertTrue(runner.run_new_daily_sequence_9(False, start_step=1))
            self.assertTrue(runner.run_new_daily_sequence_9(False, start_step=2))

        self.assertEqual([item[0] for item in calls].count("preflight"), 2)
        self.assertEqual([item[0] for item in calls].count("script"), 2)
        self.assertEqual([item[0] for item in calls].count("tower"), 2)

    def test_one_click_chain_always_skips_sequence9_hero_tower(self):
        runner = DailyRunner(SimpleNamespace(stop_current=False))

        with patch.object(runner, "run_new_daily_mode", return_value=True) as run_mode:
            self.assertTrue(
                runner.run_new_daily_chain_1_to_9(
                    False,
                    skip_hero_tower=False,
                    from_daily_chain=True,
                    start_variant="9",
                )
            )

        self.assertEqual(run_mode.call_count, 1)
        self.assertTrue(run_mode.call_args.kwargs["skip_hero_tower"])


if __name__ == "__main__":
    unittest.main()

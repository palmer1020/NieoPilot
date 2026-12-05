import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core.dar_route_runner import DEFAULT_PROFILE_MANTIS, DarRouteRunner


class MantisMap11EntryTests(unittest.TestCase):
    def _runner(self):
        runner = DarRouteRunner.__new__(DarRouteRunner)
        runner.bot = SimpleNamespace(stop_current=False)
        events = []
        runner._emit = lambda message, level: events.append((level, message))
        return runner, events

    def test_runs_10to11_then_accepts_fresh_map11_newnpc(self):
        runner, events = self._runner()
        calls = []
        runner._execute_map_entry_script = (
            lambda map_id, foreground, stop_event: calls.append(
                ("entry", map_id, foreground)
            )
            or True
        )
        runner._wait_after_to_then_check_last_map_and_newnpc = (
            lambda map_id, stop_event, **kwargs: calls.append(
                ("gate", map_id, kwargs["start_cursor"])
            )
            or (11, True)
        )

        with patch("core.dar_route_runner.kernel_cursor", return_value=73):
            ok = runner._complete_mantis_map11_entry_after_to(
                False,
                threading.Event(),
                log_tag="test-mantis",
            )

        self.assertTrue(ok)
        self.assertEqual(calls, [("entry", 11, False), ("gate", 11, 73)])
        self.assertTrue(any("10to11" in message for _level, message in events))
        self.assertTrue(any("map11 + newNpc" in message for _level, message in events))

    def test_rejects_non_map11_result_after_10to11(self):
        runner, _events = self._runner()
        runner._execute_map_entry_script = lambda *_args: True
        runner._wait_after_to_then_check_last_map_and_newnpc = (
            lambda *_args, **_kwargs: (10, True)
        )

        with patch("core.dar_route_runner.kernel_cursor", return_value=73):
            self.assertFalse(
                runner._complete_mantis_map11_entry_after_to(
                    False,
                    threading.Event(),
                    log_tag="test-mantis",
                )
            )

    def test_mantis_profile_detection_does_not_depend_on_mode_name(self):
        self.assertTrue(
            DarRouteRunner._is_mantis_dar_map11_profile(DEFAULT_PROFILE_MANTIS)
        )


if __name__ == "__main__":
    unittest.main()

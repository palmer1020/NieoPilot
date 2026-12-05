import threading
import unittest
from types import SimpleNamespace

from core.dar_route_runner import DarRouteRunner


class BaseGatePost1And1Tests(unittest.TestCase):
    def _runner(self):
        runner = DarRouteRunner.__new__(DarRouteRunner)
        runner.bot = SimpleNamespace(stop_current=False)
        events = []
        runner._emit = lambda message, level: events.append((level, message))
        runner._sleep_abortable = lambda *_args, **_kwargs: None
        return runner, events

    def test_clicks_middle_then_right_after_1and1(self):
        runner, events = self._runner()
        clicks = []
        runner._click_region = lambda key, foreground: clicks.append((key, foreground))

        ok = runner._click_base_middle_right_after_1and1(
            False,
            threading.Event(),
            log_tag="test-base-gate",
        )

        self.assertTrue(ok)
        self.assertEqual(
            clicks,
            [("刷新.基地", False), ("刷新.基地右侧", False)],
        )
        self.assertTrue(any("基地中间 → 右侧" in message for _level, message in events))

    def test_missing_right_region_fails_the_gate(self):
        runner, _events = self._runner()

        def click(key, _foreground):
            if key == "刷新.基地右侧":
                raise KeyError(key)

        runner._click_region = click

        self.assertFalse(
            runner._click_base_middle_right_after_1and1(
                False,
                threading.Event(),
                log_tag="test-base-gate",
            )
        )


if __name__ == "__main__":
    unittest.main()

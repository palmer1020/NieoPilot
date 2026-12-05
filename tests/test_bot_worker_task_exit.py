import ast
import inspect
import threading
import textwrap
import unittest
from unittest.mock import patch

from core.bot_thread import BotWorker


class _Signal:
    def __init__(self, callback=None):
        self._callback = callback

    def emit(self, *_args):
        if self._callback is not None:
            self._callback()


class BotWorkerTaskExitTests(unittest.TestCase):
    def test_completed_daily_start_finishes_once_and_reaches_cleanup(self):
        logs = []
        worker = BotWorker.__new__(BotWorker)
        worker._engine_alive = True
        worker._task_lock = threading.Lock()
        worker.active_tasks = {"daily_start_mode": "hatch"}
        worker.stop_current = False
        worker.user_stop_requested = False
        worker.is_running = False
        worker.is_paused = False
        worker._stop_event = threading.Event()
        worker.new_daily_chain_completed = False
        worker._gacha_rotation_handoff_started = False
        worker.rotation_handoff_after_chaos_timeout = False
        worker._task_swf_full_base_done = False
        worker.emit_and_log = lambda message, level="INFO": logs.append((message, level))
        worker.state_signal = _Signal()
        worker.task_done_signal = _Signal(lambda: setattr(worker, "_engine_alive", False))
        worker._start_keyboard_listener = lambda: None
        worker._stop_keyboard_listener = lambda: None
        worker._prepare_fly_pet_1337_or_stop = lambda: True
        worker._run_rare_nieo_startup_maintenance = lambda: None

        class FakeRouteRunner:
            @staticmethod
            def reset_swf_sync_state(**_kwargs):
                return None

        class FakeDailyRunner:
            @staticmethod
            def has_one_click_daily_complete_today():
                return True

        worker.dar_route_runner = FakeRouteRunner()
        worker.daily_runner = FakeDailyRunner()

        with patch("core.bot_thread.window_manager.find_window", return_value=True):
            worker.run()

        self.assertTrue(worker.new_daily_chain_completed)
        self.assertEqual(worker.active_tasks, {})
        self.assertEqual(
            sum("已完成，跳过完整链路" in message for message, _level in logs),
            1,
        )
        self.assertIn(("[引擎] 当前任务结束，已空闲", "ENGINE"), logs)

    def test_engine_dispatch_has_no_continue_other_than_idle_wait(self):
        source = inspect.getsource(BotWorker.run)
        run_node = ast.parse(textwrap.dedent(source)).body[0]
        continues = [node for node in ast.walk(run_node) if isinstance(node, ast.Continue)]

        self.assertEqual(len(continues), 1)


if __name__ == "__main__":
    unittest.main()

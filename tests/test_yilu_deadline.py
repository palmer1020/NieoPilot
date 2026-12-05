import threading
import unittest
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from core.bot_thread import BotWorker
from core.daily_runner import DailyRunner


BEIJING = timezone(timedelta(hours=8))


class YiluDeadlineTests(unittest.TestCase):
    def test_automatic_maintenance_ignores_lanlan_only_request(self):
        calls = []
        worker = BotWorker.__new__(BotWorker)
        worker.stop_current = False
        worker._stop_event = threading.Event()
        worker.emit_and_log = lambda *_args, **_kwargs: None
        worker.daily_runner = SimpleNamespace()
        worker.dar_route_runner = SimpleNamespace()
        worker._lanlan_cyan_pet_for_current_time = lambda: 347

        def restore_npc(tasks, log_tag=""):
            calls.append(("restore", dict(tasks), log_tag))
            return True

        def stop_after_prepare(*_args, **_kwargs):
            calls.append(("prepare",))
            return False

        worker._ensure_newnpc_multi_90000_for_task = restore_npc
        worker._prepare_hourly_daily_swf = stop_after_prepare

        ok = worker.run_hourly_yilu_lanlan_maintenance(
            use_foreground=False,
            run_yilu=False,
            run_lanlan=True,
        )

        self.assertTrue(ok)
        self.assertEqual(calls, [])

    def test_automatic_maintenance_does_not_check_lanlan_npc_restore(self):
        calls = []
        worker = BotWorker.__new__(BotWorker)
        worker.stop_current = False
        worker._stop_event = threading.Event()
        worker.emit_and_log = lambda *_args, **_kwargs: None
        worker.daily_runner = SimpleNamespace()
        worker.dar_route_runner = SimpleNamespace()
        worker._lanlan_cyan_pet_for_current_time = lambda: 347
        worker._ensure_newnpc_multi_90000_for_task = (
            lambda *_args, **_kwargs: False
        )
        worker._prepare_hourly_daily_swf = (
            lambda *_args, **_kwargs: calls.append("prepare") or True
        )

        ok = worker.run_hourly_yilu_lanlan_maintenance(
            use_foreground=False,
            run_yilu=False,
            run_lanlan=True,
        )

        self.assertTrue(ok)
        self.assertEqual(calls, [])

    def test_orange_scan_stops_immediately_at_window_deadline(self):
        emitted = []
        deadline = datetime(2026, 8, 14, 9, 10, tzinfo=BEIJING)
        runner = DailyRunner.__new__(DailyRunner)
        runner._emit = lambda text, level="INFO": emitted.append((level, text))
        runner._should_abort = lambda: False
        runner._beijing_now = lambda: deadline

        result = runner._wait_yilu_orange_point(
            object(),
            log_tag="依卢截止测试",
            timeout_s=45.0,
            window_deadline=deadline,
        )

        self.assertIsNone(result)
        self.assertTrue(any("窗口已于 09:10:00 结束" in text for _, text in emitted))
        self.assertFalse(any("等待依卢橙色点超时" in text for _, text in emitted))

    def test_petitem_wait_also_obeys_deadline(self):
        emitted = []
        deadline = datetime(2026, 8, 14, 9, 10, tzinfo=BEIJING)
        framework = SimpleNamespace()

        def stage2(**kwargs):
            self.assertTrue(kwargs["config"].abort_check())
            return False, None

        framework.stage2_calibration_and_petitem = stage2
        runner = DailyRunner.__new__(DailyRunner)
        runner.bot = SimpleNamespace(
            _stop_event=threading.Event(),
            stop_current=False,
            dar_route_runner=SimpleNamespace(
                _switch_pet_for_rare_mode=lambda *_args, **_kwargs: True
            ),
        )
        runner._emit = lambda text, level="INFO": emitted.append((level, text))
        runner._should_abort = lambda: False
        runner._beijing_now = lambda: deadline
        runner._ensure_unified_framework = lambda _regions: True
        runner._unified_framework = framework

        ok = runner._run_yilu_rare_battle(
            object(),
            False,
            log_tag="依卢截止测试",
            initial_cursor=0,
            window_deadline=deadline,
        )

        self.assertFalse(ok)
        self.assertTrue(any("窗口已于 09:10:00 结束" in text for _, text in emitted))

    def test_yilu_jita_uses_two_skill2_before_capture_loop(self):
        actions = []
        framework = SimpleNamespace()

        def stage2(**_kwargs):
            return True, "ok"

        def stage3(config):
            actions.extend(config.action_callback(round_idx) for round_idx in range(1, 6))
            return True

        framework.stage2_calibration_and_petitem = stage2
        framework.stage3_battle_loop = stage3
        framework.stage4_post_battle = lambda *_args, **_kwargs: None
        runner = DailyRunner.__new__(DailyRunner)
        runner.bot = SimpleNamespace(
            _stop_event=threading.Event(),
            stop_current=False,
            dar_route_runner=SimpleNamespace(
                _switch_pet_for_rare_mode=lambda *_args, **_kwargs: True
            ),
        )
        runner._emit = lambda *_args, **_kwargs: None
        runner._should_abort = lambda: False
        runner._ensure_unified_framework = lambda _regions: True
        runner._unified_framework = framework
        runner._append_yilu_daily_record = (
            lambda *, phase, note="": actions.append(f"record:{phase}") or True
        )
        runner._run_yilu_release_from_closed_bag = (
            lambda *_args, **_kwargs: actions.append("release") or True
        )

        ok = runner._run_yilu_rare_battle(
            object(),
            False,
            log_tag="依卢二技能次数测试",
            initial_cursor=0,
        )

        self.assertTrue(ok)
        self.assertEqual(
            actions[:5], ["skill", "switch", "skill2", "skill2", "skill"]
        )

    def test_capture_record_is_written_before_release(self):
        events = []
        framework = SimpleNamespace(
            stage2_calibration_and_petitem=lambda **_kwargs: (True, "ok"),
            stage3_battle_loop=lambda _config: True,
            stage4_post_battle=lambda *_args, **_kwargs: events.append("stage4"),
        )
        runner = DailyRunner.__new__(DailyRunner)
        runner.bot = SimpleNamespace(
            _stop_event=threading.Event(),
            stop_current=False,
            dar_route_runner=SimpleNamespace(
                _switch_pet_for_rare_mode=lambda *_args, **_kwargs: True
            ),
        )
        runner._emit = lambda *_args, **_kwargs: None
        runner._should_abort = lambda: False
        runner._ensure_unified_framework = lambda _regions: True
        runner._unified_framework = framework
        runner._append_yilu_daily_record = (
            lambda *, phase, note="": events.append(f"record:{phase}") or True
        )
        runner._run_yilu_release_from_closed_bag = (
            lambda *_args, **_kwargs: events.append("release") or True
        )

        self.assertTrue(
            runner._run_yilu_rare_battle(
                object(), False, log_tag="依卢记录顺序测试", initial_cursor=0
            )
        )
        self.assertEqual(events, ["stage4", "record:captured", "release"])

    def test_capture_and_release_records_are_distinct(self):
        now = datetime(2026, 8, 14, 9, 5, tzinfo=BEIJING)
        with TemporaryDirectory() as temp_dir:
            runner = DailyRunner.__new__(DailyRunner)
            runner._emit = lambda *_args, **_kwargs: None
            runner._beijing_now = lambda: now
            runner._yilu_daily_record_csv_path = lambda: f"{temp_dir}/yilu.csv"

            self.assertTrue(runner._append_yilu_daily_record(phase="captured"))
            self.assertTrue(runner.has_yilu_capture_record_today(now))
            self.assertFalse(runner.has_yilu_release_record_today(now))

            self.assertTrue(runner._append_yilu_daily_record(phase="released"))
            self.assertTrue(runner.has_yilu_release_record_today(now))

    def test_hourly_worker_rejects_stale_yilu_before_swf_or_reconnect(self):
        emitted = []
        now = datetime(2026, 8, 14, 9, 10, tzinfo=BEIJING)
        worker = BotWorker.__new__(BotWorker)
        worker.stop_current = False
        worker._stop_event = threading.Event()
        worker.emit_and_log = lambda text, level="INFO": emitted.append((level, text))
        worker.daily_runner = SimpleNamespace(_beijing_now=lambda: now)
        worker.dar_route_runner = SimpleNamespace()
        worker._prepare_hourly_daily_swf = lambda *_args, **_kwargs: self.fail(
            "过期依卢不应准备SWF"
        )

        ok = worker.run_hourly_yilu_lanlan_maintenance(
            use_foreground=False,
            run_yilu=True,
            run_lanlan=False,
            yilu_deadline=now,
        )

        self.assertTrue(ok)
        self.assertTrue(any("窗口已于 09:10:00 结束" in text for _, text in emitted))


if __name__ == "__main__":
    unittest.main()

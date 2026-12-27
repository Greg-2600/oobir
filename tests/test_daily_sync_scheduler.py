"""Offline unit tests for scripts/daily_sync_scheduler.py."""

import os
import runpy
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import daily_sync_scheduler as scheduler


class Clock:
    """Minimal datetime stand-in with a movable now() for scheduler tests."""

    def __init__(self, value):
        self.value = value

    def now(self):
        return self.value


class TestRunSync(unittest.TestCase):
    def test_runs_daily_sync_script_without_checking_exit_code(self):
        with patch.object(
            scheduler.subprocess,
            "run",
            return_value=SimpleNamespace(returncode=7),
        ) as run:
            self.assertEqual(scheduler.run_sync(), 7)

        command = run.call_args.args[0]
        self.assertEqual(command[1], scheduler.SYNC_SCRIPT)
        self.assertEqual(
            run.call_args.kwargs["cwd"], os.path.dirname(scheduler.SCRIPT_DIR)
        )
        self.assertFalse(run.call_args.kwargs["check"])


class TestRunSyncSubprocess(unittest.TestCase):
    def test_propagates_real_child_exit_codes_without_network(self):
        for exit_code in (0, 7):
            with (
                self.subTest(exit_code=exit_code),
                tempfile.TemporaryDirectory() as temp_dir,
            ):
                script = Path(temp_dir) / "child.py"
                script.write_text(f"raise SystemExit({exit_code})\n", encoding="utf-8")
                with (
                    patch.object(scheduler, "SYNC_SCRIPT", str(script)),
                    patch.object(
                        scheduler, "SCRIPT_DIR", str(Path(temp_dir) / "scripts")
                    ),
                    redirect_stdout(StringIO()),
                ):
                    self.assertEqual(scheduler.run_sync(), exit_code)


class TestNextRunTime(unittest.TestCase):
    def next_run(self, now):
        with (
            patch.object(scheduler, "SYNC_HOUR", 18),
            patch.object(scheduler, "SYNC_MINUTE", 0),
            patch.object(scheduler, "datetime", Clock(now)),
        ):
            return scheduler.next_run_time()

    def test_later_today_when_before_schedule(self):
        result = self.next_run(datetime(2024, 1, 3, 9, 0))
        self.assertEqual(result, datetime(2024, 1, 3, 18, 0))

    def test_tomorrow_when_schedule_already_passed(self):
        result = self.next_run(datetime(2024, 1, 3, 19, 0))
        self.assertEqual(result, datetime(2024, 1, 4, 18, 0))

    def test_skips_weekend_after_friday(self):
        result = self.next_run(datetime(2024, 1, 5, 19, 0))
        self.assertEqual(result, datetime(2024, 1, 8, 18, 0))

    def test_skips_weekend_when_target_is_saturday(self):
        result = self.next_run(datetime(2024, 1, 6, 9, 0))
        self.assertEqual(result, datetime(2024, 1, 8, 18, 0))


class TestMain(unittest.TestCase):
    def test_runs_on_startup_and_loop(self):
        target = datetime(2024, 1, 3, 18, 0)
        clock = Clock(datetime(2024, 1, 3, 9, 0))

        def jump_to_target(_seconds):
            clock.value = target

        stop = RuntimeError("stop scheduling")
        with (
            patch.object(scheduler, "SYNC_ON_STARTUP", True),
            patch.object(scheduler, "datetime", clock),
            patch.object(scheduler.time, "sleep", side_effect=jump_to_target) as sleep,
            patch.object(
                scheduler, "next_run_time", side_effect=[target, stop]
            ) as next_run,
            patch.object(scheduler, "run_sync") as run_sync,
            self.assertRaises(RuntimeError),
        ):
            scheduler.main()

        self.assertEqual(run_sync.call_count, 2)
        self.assertEqual(next_run.call_count, 2)
        sleep.assert_called_once_with(60.0)

    def test_does_not_run_on_startup_when_disabled(self):
        stop = RuntimeError("stop scheduling")
        with (
            patch.object(scheduler, "SYNC_ON_STARTUP", False),
            patch.object(scheduler, "next_run_time", side_effect=stop),
            patch.object(scheduler, "run_sync") as run_sync,
            self.assertRaises(RuntimeError),
        ):
            scheduler.main()
        run_sync.assert_not_called()


class TestModuleEntrypoint(unittest.TestCase):
    def test_script_entrypoint_starts_the_scheduler(self):
        stop = RuntimeError("stop scheduling")
        with (
            patch.dict(os.environ, {"SYNC_ON_STARTUP": "0"}, clear=False),
            patch.object(scheduler.time, "sleep", side_effect=stop),
            redirect_stdout(StringIO()) as output,
            self.assertRaises(RuntimeError),
        ):
            runpy.run_path(scheduler.__file__, run_name="__main__")

        self.assertIn("daily-sync scheduler started", output.getvalue())


class TestScheduleConfigParsing(unittest.TestCase):
    """Environment-driven schedule configuration edge cases (#441)."""

    def load_module(self, env=None):
        """Import the scheduler script fresh with the given environment."""
        base = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("SYNC_")
        }
        if env:
            base.update(env)
        with patch.dict(os.environ, base, clear=True):
            return runpy.run_path(scheduler.__file__, run_name="scheduler_config_probe")

    def test_defaults_when_environment_is_unset(self):
        module = self.load_module()
        self.assertEqual(module["SYNC_HOUR"], 18)
        self.assertEqual(module["SYNC_MINUTE"], 0)
        self.assertFalse(module["SYNC_ON_STARTUP"])

    def test_invalid_sync_hour_rejected_at_import(self):
        with self.assertRaises(ValueError):
            self.load_module({"SYNC_HOUR": "not-a-number"})

    def test_invalid_sync_minute_rejected_at_import(self):
        with self.assertRaises(ValueError):
            self.load_module({"SYNC_MINUTE": ""})

    def test_out_of_range_hour_parses_but_fails_when_scheduling(self):
        with (
            patch.object(scheduler, "SYNC_HOUR", 25),
            patch.object(scheduler, "datetime", Clock(datetime(2024, 1, 3, 9, 0))),
            self.assertRaises(ValueError),
        ):
            scheduler.next_run_time()

    def test_out_of_range_minute_parses_but_fails_when_scheduling(self):
        with (
            patch.object(scheduler, "SYNC_MINUTE", 60),
            patch.object(scheduler, "datetime", Clock(datetime(2024, 1, 3, 9, 0))),
            self.assertRaises(ValueError),
        ):
            scheduler.next_run_time()

    def test_negative_hour_fails_when_scheduling(self):
        with (
            patch.object(scheduler, "SYNC_HOUR", -1),
            patch.object(scheduler, "datetime", Clock(datetime(2024, 1, 3, 9, 0))),
            self.assertRaises(ValueError),
        ):
            scheduler.next_run_time()


class TestSyncOnStartupParsing(unittest.TestCase):
    """Only the exact value ``1`` enables startup sync (#441)."""

    def test_startup_enabled_only_for_exact_one(self):
        for value, expected in [
            ("1", True),
            ("0", False),
            ("", False),
            ("true", False),
            ("yes", False),
            ("01", False),
        ]:
            with (
                self.subTest(value=value),
                patch.dict(os.environ, {"SYNC_ON_STARTUP": value}, clear=False),
            ):
                module = runpy.run_path(
                    scheduler.__file__, run_name="scheduler_startup_probe"
                )
            self.assertEqual(module["SYNC_ON_STARTUP"], expected)

    def test_startup_disabled_when_environment_is_unset(self):
        base = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("SYNC_")
        }
        with patch.dict(os.environ, base, clear=True):
            module = runpy.run_path(
                scheduler.__file__, run_name="scheduler_startup_probe"
            )
        self.assertFalse(module["SYNC_ON_STARTUP"])


class TestTimezoneBoundaries(unittest.TestCase):
    """Timezone-aware and calendar-boundary scheduling (#441)."""

    def next_run(self, now):
        with (
            patch.object(scheduler, "SYNC_HOUR", 18),
            patch.object(scheduler, "SYNC_MINUTE", 0),
            patch.object(scheduler, "datetime", Clock(now)),
        ):
            return scheduler.next_run_time()

    def test_timezone_aware_now_keeps_tzinfo_and_wall_time(self):
        tz = timezone(timedelta(hours=-5))
        result = self.next_run(datetime(2024, 1, 3, 9, 0, tzinfo=tz))
        self.assertEqual(result, datetime(2024, 1, 3, 18, 0, tzinfo=tz))
        self.assertEqual(result.utcoffset(), timedelta(hours=-5))

    def test_timezone_aware_now_past_schedule_stays_in_same_timezone(self):
        tz = timezone(timedelta(hours=5, minutes=30))
        result = self.next_run(datetime(2024, 1, 4, 19, 0, tzinfo=tz))
        self.assertEqual(result, datetime(2024, 1, 5, 18, 0, tzinfo=tz))

    def test_exactly_at_schedule_time_moves_to_next_day(self):
        result = self.next_run(datetime(2024, 1, 3, 18, 0, 0, 0))
        self.assertEqual(result, datetime(2024, 1, 4, 18, 0))

    def test_one_microsecond_before_schedule_stays_today(self):
        result = self.next_run(datetime(2024, 1, 3, 17, 59, 59, 999999))
        self.assertEqual(result, datetime(2024, 1, 3, 18, 0))

    def test_friday_evening_rolls_over_weekend_into_new_year(self):
        result = self.next_run(datetime(2023, 12, 29, 19, 0))
        self.assertEqual(result, datetime(2024, 1, 1, 18, 0))

    def test_friday_evening_rolls_over_weekend_into_next_month(self):
        result = self.next_run(datetime(2025, 5, 30, 19, 0))
        self.assertEqual(result, datetime(2025, 6, 2, 18, 0))

    def test_sunday_evening_moves_to_monday(self):
        result = self.next_run(datetime(2024, 1, 7, 19, 0))
        self.assertEqual(result, datetime(2024, 1, 8, 18, 0))


class TestDisabledSchedulerBehavior(unittest.TestCase):
    """Startup sync disabled must not run any sync before scheduling (#441)."""

    def test_disabled_startup_reports_state_and_waits_without_syncing(self):
        stop = RuntimeError("stop scheduling")
        with (
            patch.object(scheduler, "SYNC_ON_STARTUP", False),
            patch.object(scheduler, "datetime", Clock(datetime(2024, 1, 3, 9, 0))),
            patch.object(scheduler.time, "sleep", side_effect=stop) as sleep,
            patch.object(scheduler, "run_sync") as run_sync,
            redirect_stdout(StringIO()) as output,
            self.assertRaises(RuntimeError),
        ):
            scheduler.main()
        self.assertIn("Sync on startup: False", output.getvalue())
        run_sync.assert_not_called()
        sleep.assert_called_once()

    def test_enabled_startup_runs_sync_before_waiting(self):
        stop = RuntimeError("stop scheduling")
        target = datetime(2024, 1, 3, 18, 0)
        clock = Clock(datetime(2024, 1, 3, 9, 0))

        def jump_to_target(_seconds):
            clock.value = target

        with (
            patch.object(scheduler, "SYNC_ON_STARTUP", True),
            patch.object(scheduler, "datetime", clock),
            patch.object(scheduler.time, "sleep", side_effect=jump_to_target),
            patch.object(scheduler, "next_run_time", side_effect=[target, stop]),
            patch.object(scheduler, "run_sync") as run_sync,
            self.assertRaises(RuntimeError),
        ):
            scheduler.main()
        self.assertEqual(run_sync.call_count, 2)


class TestIdempotentStartStopCycles(unittest.TestCase):
    """Repeated start/stop cycles must not accumulate scheduler state (#441)."""

    def test_repeated_next_run_time_is_stable(self):
        clock = Clock(datetime(2024, 1, 5, 19, 0))
        results = set()
        for _ in range(3):
            with (
                patch.object(scheduler, "SYNC_HOUR", 18),
                patch.object(scheduler, "SYNC_MINUTE", 0),
                patch.object(scheduler, "datetime", clock),
            ):
                results.add(scheduler.next_run_time())
        self.assertEqual(results, {datetime(2024, 1, 8, 18, 0)})

    def test_repeated_main_cycles_are_independent(self):
        for cycle in range(2):
            with self.subTest(cycle=cycle):
                stop = RuntimeError("stop scheduling")
                with (
                    patch.object(scheduler, "SYNC_ON_STARTUP", False),
                    patch.object(scheduler, "next_run_time", side_effect=stop),
                    patch.object(scheduler, "run_sync") as run_sync,
                    self.assertRaises(RuntimeError),
                ):
                    scheduler.main()
                run_sync.assert_not_called()

    def test_each_startup_cycle_syncs_exactly_twice(self):
        for cycle in range(2):
            with self.subTest(cycle=cycle):
                target = datetime(2024, 1, 3, 18, 0)
                clock = Clock(datetime(2024, 1, 3, 9, 0))

                def jump_to_target(_seconds, clock=clock, target=target):
                    clock.value = target

                stop = RuntimeError("stop scheduling")
                with (
                    patch.object(scheduler, "SYNC_ON_STARTUP", True),
                    patch.object(scheduler, "datetime", clock),
                    patch.object(scheduler.time, "sleep", side_effect=jump_to_target),
                    patch.object(
                        scheduler, "next_run_time", side_effect=[target, stop]
                    ),
                    patch.object(scheduler, "run_sync") as run_sync,
                    self.assertRaises(RuntimeError),
                ):
                    scheduler.main()
                self.assertEqual(run_sync.call_count, 2)

    def test_repeated_run_sync_reports_same_exit_code(self):
        with patch.object(
            scheduler.subprocess,
            "run",
            return_value=SimpleNamespace(returncode=3),
        ):
            self.assertEqual(scheduler.run_sync(), 3)
            self.assertEqual(scheduler.run_sync(), 3)


if __name__ == "__main__":
    unittest.main()

"""Offline unit tests for scripts/ml_retrain_scheduler.py."""

import os
import runpy
import sys
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import ml_retrain_scheduler as scheduler


class Clock:
    """Minimal datetime stand-in with a movable now() for scheduler tests."""

    def __init__(self, value):
        self.value = value

    def now(self):
        return self.value


class TestRunRetrain(unittest.TestCase):
    def test_runs_offline_training_cli_without_checking_exit_code(self):
        with patch.object(
            scheduler.subprocess,
            "run",
            return_value=SimpleNamespace(returncode=7),
        ) as run:
            self.assertEqual(scheduler.run_retrain(), 7)

        self.assertEqual(run.call_args.args[0], [sys.executable, "-m", "ml", "train"])
        self.assertEqual(run.call_args.kwargs["cwd"], scheduler.PROJECT_ROOT)
        self.assertFalse(run.call_args.kwargs["check"])


class TestNextRunTime(unittest.TestCase):
    def next_run(self, now, hour=19, minute=0):
        with (
            patch.object(scheduler, "RETRAIN_HOUR", hour),
            patch.object(scheduler, "RETRAIN_MINUTE", minute),
            patch.object(scheduler, "datetime", Clock(now)),
        ):
            return scheduler.next_run_time()

    def test_later_today_when_before_schedule(self):
        result = self.next_run(datetime(2024, 1, 3, 9, 0))
        self.assertEqual(result, datetime(2024, 1, 3, 19, 0))

    def test_tomorrow_when_schedule_already_passed(self):
        result = self.next_run(datetime(2024, 1, 3, 20, 0))
        self.assertEqual(result, datetime(2024, 1, 4, 19, 0))

    def test_skips_weekend_after_friday(self):
        result = self.next_run(datetime(2024, 1, 5, 20, 0))
        self.assertEqual(result, datetime(2024, 1, 8, 19, 0))

    def test_skips_weekend_when_target_is_saturday(self):
        result = self.next_run(datetime(2024, 1, 6, 9, 0))
        self.assertEqual(result, datetime(2024, 1, 8, 19, 0))

    def test_honours_configured_hour_and_minute(self):
        result = self.next_run(datetime(2024, 1, 3, 9, 0), hour=6, minute=30)
        self.assertEqual(result, datetime(2024, 1, 4, 6, 30))


class TestMain(unittest.TestCase):
    def test_once_runs_single_retrain_and_returns_exit_code(self):
        with patch.object(scheduler, "run_retrain", return_value=5) as run:
            self.assertEqual(scheduler.main(["--once"]), 5)
        run.assert_called_once_with()

    def test_runs_on_startup_and_loop(self):
        target = datetime(2024, 1, 3, 19, 0)
        clock = Clock(datetime(2024, 1, 3, 9, 0))

        def jump_to_target(_seconds):
            clock.value = target

        stop = RuntimeError("stop scheduling")
        with (
            patch.object(scheduler, "RETRAIN_ON_STARTUP", True),
            patch.object(scheduler, "datetime", clock),
            patch.object(scheduler.time, "sleep", side_effect=jump_to_target) as sleep,
            patch.object(
                scheduler, "next_run_time", side_effect=[target, stop]
            ) as next_run,
            patch.object(scheduler, "run_retrain") as run_retrain,
            self.assertRaises(RuntimeError),
        ):
            scheduler.main([])

        self.assertEqual(run_retrain.call_count, 2)
        self.assertEqual(next_run.call_count, 2)
        sleep.assert_called_once_with(60.0)

    def test_does_not_run_on_startup_when_disabled(self):
        stop = RuntimeError("stop scheduling")
        with (
            patch.object(scheduler, "RETRAIN_ON_STARTUP", False),
            patch.object(scheduler, "next_run_time", side_effect=stop),
            patch.object(scheduler, "run_retrain") as run_retrain,
            self.assertRaises(RuntimeError),
        ):
            scheduler.main([])
        run_retrain.assert_not_called()


class TestModuleEntrypoint(unittest.TestCase):
    def test_running_as_script_exits_with_retrain_code(self):
        argv = ["ml_retrain_scheduler.py", "--once"]
        with (
            patch.object(sys, "argv", argv),
            patch(
                "subprocess.run",
                return_value=SimpleNamespace(returncode=5),
            ) as run,
            redirect_stdout(StringIO()),
            self.assertRaises(SystemExit) as raised,
        ):
            runpy.run_path(str(scheduler.__file__), run_name="__main__")

        self.assertEqual(raised.exception.code, 5)
        self.assertEqual(run.call_args.args[0], [sys.executable, "-m", "ml", "train"])


if __name__ == "__main__":
    unittest.main()

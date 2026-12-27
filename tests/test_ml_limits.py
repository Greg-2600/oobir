"""Deterministic offline unit tests for the ml.limits concurrency guard.

Covers boundary values (slot clamping, limit boundaries, re-entrancy),
invalid or missing inputs (bad/missing environment overrides, disabled
cross-process lock), and the default limits, without network access or
live services.
"""

import importlib
import os
import tempfile
import threading
import unittest
from contextlib import contextmanager
from unittest import mock

import job_lock
from ml import config, limits


def _env_without(*keys):
    """Return a copy of the environment with ``keys`` removed."""
    env = dict(os.environ)
    for key in keys:
        env.pop(key, None)
    return env


class _EnvReloadMixin:
    """Snapshot/restore the environment and reload ml.config around tests."""

    def setUp(self):
        self._saved_env = dict(os.environ)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._saved_env)
        importlib.reload(config)
        assert limits._GUARD._active == 0, "guard left a slot held"

    @contextmanager
    def _reload_with(self, env):
        with mock.patch.dict(os.environ, env, clear=True):
            importlib.reload(config)
            yield


class TestDefaultAndInvalidLimitInputs(_EnvReloadMixin, unittest.TestCase):
    """Default limits and parsing of invalid OOOBIR_ML_MAX_CONCURRENT input."""

    def test_default_is_one_when_env_missing(self):
        with self._reload_with(_env_without("OOOBIR_ML_MAX_CONCURRENT")):
            self.assertEqual(config.MAX_CONCURRENT, 1)

    def test_invalid_values_fall_back_to_default(self):
        for raw in ("not_a_number", "", "   ", "3.5", "1e2", "0x2"):
            with (
                self.subTest(raw=raw),
                self._reload_with(
                    _env_without("OOOBIR_ML_MAX_CONCURRENT")
                    | {"OOOBIR_ML_MAX_CONCURRENT": raw}
                ),
            ):
                self.assertEqual(config.MAX_CONCURRENT, 1)

    def test_boundary_values_are_clamped_to_at_least_one(self):
        for raw, expected in (("0", 1), ("-1", 1), ("-100", 1), ("1", 1), ("2", 2)):
            with (
                self.subTest(raw=raw),
                self._reload_with(
                    _env_without("OOOBIR_ML_MAX_CONCURRENT")
                    | {"OOOBIR_ML_MAX_CONCURRENT": raw}
                ),
            ):
                self.assertEqual(config.MAX_CONCURRENT, expected)


class TestGuardLimitClamping(unittest.TestCase):
    """The guard clamps even a patched config value to a usable boundary."""

    def test_limit_clamps_zero_and_negative_to_one(self):
        for value in (0, -1, -100):
            with (
                self.subTest(value=value),
                mock.patch.object(config, "MAX_CONCURRENT", value),
            ):
                self.assertEqual(limits._GUARD._limit(), 1)

    def test_limit_truncates_non_integer_config_value(self):
        with mock.patch.object(config, "MAX_CONCURRENT", 2.9):
            self.assertEqual(limits._GUARD._limit(), 2)

    def test_limit_passes_positive_integers_through(self):
        for value in (1, 2, 8):
            with (
                self.subTest(value=value),
                mock.patch.object(config, "MAX_CONCURRENT", value),
            ):
                self.assertEqual(limits._GUARD._limit(), value)


class _SlotHolder:
    """Hold one heavy-job slot in a background thread until released."""

    def __init__(self, kind="test"):
        self._kind = kind
        self._started = threading.Event()
        self._release = threading.Event()
        self._error = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        try:
            with limits.heavy_job(self._kind):
                self._started.set()
                self._release.wait(30)
        except BaseException as exc:  # pragma: no cover - defensive
            self._error = exc
            self._started.set()

    def __enter__(self):
        self._thread.start()
        assert self._started.wait(30), "slot holder did not start"
        if self._error is not None:
            raise self._error
        return self

    def __exit__(self, *exc_info):
        self._release.set()
        self._thread.join(30)
        assert not self._thread.is_alive(), "slot holder did not finish"
        if self._error is not None:
            raise self._error
        return False


class TestHeavyJobGuardBoundaries(unittest.TestCase):
    """Slot boundaries, re-entrancy, and error messages of the guard."""

    def tearDown(self):
        self.assertEqual(limits._GUARD._active, 0)

    def test_busy_is_a_runtime_error(self):
        self.assertTrue(issubclass(limits.HeavyJobBusy, RuntimeError))

    def test_default_kind_acquires_and_releases(self):
        with limits.heavy_job():
            pass
        self.assertEqual(limits._GUARD._active, 0)

    def test_second_job_at_limit_one_is_rejected(self):
        with (
            mock.patch.object(config, "MAX_CONCURRENT", 1),
            _SlotHolder(),
            self.assertRaises(limits.HeavyJobBusy) as caught,
            limits.heavy_job("second"),
        ):
            pass
        message = str(caught.exception)
        self.assertIn("OOOBIR_ML_MAX_CONCURRENT=1", message)
        self.assertIn("retry later", message)

    def test_rejection_message_reports_clamped_limit(self):
        with (
            mock.patch.object(config, "MAX_CONCURRENT", 0),
            _SlotHolder(),
            self.assertRaises(limits.HeavyJobBusy) as caught,
            limits.heavy_job("second"),
        ):
            pass
        self.assertIn("OOOBIR_ML_MAX_CONCURRENT=1", str(caught.exception))

    def test_two_slots_allow_two_jobs_but_reject_a_third(self):
        with (
            mock.patch.object(config, "MAX_CONCURRENT", 2),
            _SlotHolder("first"),
            _SlotHolder("second"),
            self.assertRaises(limits.HeavyJobBusy),
            limits.heavy_job("third"),
        ):
            pass

    def test_all_kinds_share_one_counter(self):
        with (
            mock.patch.object(config, "MAX_CONCURRENT", 1),
            _SlotHolder("train"),
            self.assertRaises(limits.HeavyJobBusy),
            limits.heavy_job("backtest"),
        ):
            pass

    def test_slot_is_freed_after_holder_exits(self):
        with mock.patch.object(config, "MAX_CONCURRENT", 1), _SlotHolder():
            pass
        with limits.heavy_job("after"):
            pass

    def test_nested_acquire_on_same_thread_is_reentrant(self):
        with mock.patch.object(config, "MAX_CONCURRENT", 1):
            with limits.heavy_job("outer"):
                self.assertEqual(limits._GUARD._active, 1)
                with limits.heavy_job("inner"):
                    # Nesting must not consume a second slot.
                    self.assertEqual(limits._GUARD._active, 1)
                    with limits.heavy_job("deeper"):
                        self.assertEqual(limits._GUARD._active, 1)
                # The inner exit must not release the outer slot.
                self.assertEqual(limits._GUARD._active, 1)
            self.assertEqual(limits._GUARD._active, 0)
            with limits.heavy_job("after"):
                pass

    def test_reentrant_body_runs_only_while_depth_held(self):
        events = []
        with limits.heavy_job("outer"):
            events.append("outer-enter")
            with limits.heavy_job("inner"):
                events.append("inner")
            events.append("outer-exit")
        self.assertEqual(events, ["outer-enter", "inner", "outer-exit"])

    def test_guarded_releases_slot_after_failure(self):
        @limits.guarded("exploding")
        def explode():
            raise RuntimeError("boom")

        with self.assertRaises(RuntimeError):
            explode()
        with limits.heavy_job("after"):
            pass


class TestGuardedDecorator(unittest.TestCase):
    """The guarded decorator forwards values and preserves metadata."""

    def test_forwards_arguments_and_return_value(self):
        @limits.guarded("math")
        def add(left, right=0):
            """Add two numbers."""
            return left + right

        self.assertEqual(add(2, right=3), 5)
        self.assertEqual(add(2), 2)

    def test_preserves_function_metadata(self):
        @limits.guarded("meta")
        def documented():
            """Docstring stays."""

        self.assertEqual(documented.__name__, "documented")
        self.assertEqual(documented.__doc__, "Docstring stays.")


class TestSharedHeavyLockInputs(_EnvReloadMixin, unittest.TestCase):
    """Missing, falsy, and enabled OOBIR_HEAVY_JOB_LOCK inputs."""

    def test_missing_env_disables_shared_lock(self):
        with self._reload_with(_env_without("OOBIR_HEAVY_JOB_LOCK")):
            self.assertIsNone(job_lock.heavy_lock_path())

    def test_falsy_values_disable_shared_lock(self):
        for raw in ("", "   ", "0", "false", "no", "off", "FALSE", "Off"):
            with (
                self.subTest(raw=raw),
                self._reload_with({"OOBIR_HEAVY_JOB_LOCK": raw}),
            ):
                self.assertIsNone(job_lock.heavy_lock_path())

    def test_truthy_flag_uses_default_lock_path(self):
        for raw in ("1", "true", "yes", "on", "TRUE"):
            with (
                self.subTest(raw=raw),
                self._reload_with({"OOBIR_HEAVY_JOB_LOCK": raw}),
            ):
                self.assertEqual(
                    job_lock.heavy_lock_path(), job_lock.DEFAULT_HEAVY_LOCK
                )

    def test_custom_path_is_used_verbatim(self):
        with self._reload_with({"OOBIR_HEAVY_JOB_LOCK": "/tmp/custom-heavy.lock"}):
            self.assertEqual(job_lock.heavy_lock_path(), "/tmp/custom-heavy.lock")

    def test_guard_runs_without_touching_any_lock_when_disabled(self):
        env = _env_without("OOBIR_HEAVY_JOB_LOCK")
        with (
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.object(
                job_lock, "heavy_lock_path", return_value=None
            ) as path_probe,
            limits.heavy_job("no-lock"),
        ):
            pass
        self.assertEqual(path_probe.call_count, 1)

    def test_guard_locks_the_configured_path_and_releases_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = os.path.join(tmp, "heavy.lock")
            env = _env_without("OOBIR_HEAVY_JOB_LOCK") | {
                "OOBIR_HEAVY_JOB_LOCK": lock_path
            }
            with (
                mock.patch.dict(os.environ, env, clear=True),
                limits.heavy_job("locked"),
            ):
                pass
            # The lock file stays in place and is free once the job completes.
            self.assertTrue(os.path.exists(lock_path))
            with job_lock.file_lock(lock_path):
                pass

    def test_shared_lock_held_elsewhere_rejects_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = os.path.join(tmp, "heavy.lock")
            env = _env_without("OOBIR_HEAVY_JOB_LOCK") | {
                "OOBIR_HEAVY_JOB_LOCK": lock_path
            }
            with (
                mock.patch.dict(os.environ, env, clear=True),
                job_lock.file_lock(lock_path),
                self.assertRaises(limits.HeavyJobBusy) as caught,
                limits.heavy_job("blocked"),
            ):
                pass
            self.assertIn(lock_path, str(caught.exception))
            self.assertIn("retry later", str(caught.exception))
            with limits.heavy_job("after"):
                pass


if __name__ == "__main__":
    unittest.main()

"""Concurrency guard for heavy ML training and backtest work.

At most ``OOOBIR_ML_MAX_CONCURRENT`` heavy ML jobs may run in this process.
Calls on the same thread are re-entrant, so an ``explore`` run that trains a
model and then runs a backtest counts as a single job. When
``OOBIR_HEAVY_JOB_LOCK`` is enabled, the job also takes the shared cross-process
lock used by the daily sync.
"""

from __future__ import annotations

import functools
import threading
from contextlib import contextmanager

import job_lock

from . import config


class HeavyJobBusy(RuntimeError):
    """Raised when another ML train/backtest or heavy job is already running."""


class _Guard:
    def __init__(self):
        self._lock = threading.Lock()
        self._active = 0
        self._local = threading.local()

    def _limit(self) -> int:
        return max(1, int(config.MAX_CONCURRENT))

    @contextmanager
    def acquire(self, kind: str = "ML job"):
        depth = getattr(self._local, "depth", 0)
        if depth:
            self._local.depth = depth + 1
            try:
                yield
            finally:
                self._local.depth = depth
            return

        with self._lock:
            if self._active >= self._limit():
                raise HeavyJobBusy(
                    "Another ML train/backtest is already running "
                    f"(OOOBIR_ML_MAX_CONCURRENT={self._limit()}); retry later."
                )
            self._active += 1

        heavy_lock = job_lock.heavy_lock_path()
        try:
            if heavy_lock:
                try:
                    with job_lock.file_lock(heavy_lock):
                        self._local.depth = 1
                        try:
                            yield
                        finally:
                            self._local.depth = 0
                except job_lock.LockBusy as exc:
                    raise HeavyJobBusy(
                        "A daily sync or other heavy job is already running "
                        f"(lock: {exc.path}); retry later."
                    ) from exc
            else:
                self._local.depth = 1
                try:
                    yield
                finally:
                    self._local.depth = 0
        finally:
            with self._lock:
                self._active -= 1


_GUARD = _Guard()


def heavy_job(kind: str = "ML job"):
    """Return a context manager that reserves a heavy ML job slot."""
    return _GUARD.acquire(kind)


def guarded(kind: str):
    """Decorate a callable so it runs under a heavy ML job slot."""

    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            with heavy_job(kind):
                return func(*args, **kwargs)

        return wrapper

    return decorator

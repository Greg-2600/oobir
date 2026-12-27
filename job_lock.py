"""Advisory file locks shared by memory-heavy OOBIR jobs.

The daily sync and ML training/backtests use this module so one host does not
run two heavy jobs at once on a small (for example 4 GB) server. Locks are
advisory ``flock`` locks: the OS releases them automatically when the process
exits, so a crashed job cannot leave a permanently held lock behind.

Stale-lock policy: the kernel lock, never the lock file, decides who holds a
lock. The module stores no owner PID or timestamp, never expires a lock by
time, and never removes or recreates the lock file. A file left behind by a
crashed job is therefore locked again in place, and a wall-clock change can
neither expire a live lock nor keep a released one held. :class:`LockBusy`
always means a running process holds the lock, so the lock file must not be
deleted to clear it: a new job would then lock a different file and run next
to the active holder. If the lock file is removed anyway while a lock is being
taken, the acquisition is retried on the file now at the path instead of
keeping a lock that no other job can see.

Environment variables:
    OOBIR_SYNC_LOCK       Path for the daily sync lock (default: a file named
                          ``oobir-daily-sync.lock`` in the process temporary
                          directory, ``tempfile.gettempdir()``, often ``/tmp``
                          and overridable with ``TMPDIR``).
    OOBIR_HEAVY_JOB_LOCK  Optional cross-guard. Set to a path, or to ``1`` /
                          ``true`` for the default ``oobir-heavy-job.lock`` in
                          the process temporary directory. When enabled, the
                          daily sync and ML jobs share this lock.
"""

from __future__ import annotations

import errno
import fcntl
import os
import tempfile
from contextlib import contextmanager

DEFAULT_SYNC_LOCK = os.path.join(tempfile.gettempdir(), "oobir-daily-sync.lock")
DEFAULT_HEAVY_LOCK = os.path.join(tempfile.gettempdir(), "oobir-heavy-job.lock")

_TRUTHY = {"1", "true", "yes", "on"}
_FALSY = {"", "0", "false", "no", "off"}

# Attempts to open and lock the file currently named by the lock path before
# giving up because something keeps removing or replacing it.
_MAX_ACQUIRE_ATTEMPTS = 3


class LockBusy(RuntimeError):
    """Raised when a non-blocking lock is already held by another process."""

    def __init__(self, path: str):
        self.path = path
        super().__init__(f"lock already held: {path}")


class LockReplaced(RuntimeError):
    """Raised when the lock file keeps being removed or replaced while locking."""

    def __init__(self, path: str):
        self.path = path
        super().__init__(f"lock file replaced while acquiring: {path}")


def sync_lock_path() -> str:
    """Return the daily sync lock path from the environment."""
    return os.environ.get("OOBIR_SYNC_LOCK") or DEFAULT_SYNC_LOCK


def heavy_lock_path() -> str | None:
    """Return the optional shared heavy-job lock path, or None when disabled."""
    raw = os.environ.get("OOBIR_HEAVY_JOB_LOCK")
    if raw is None:
        return None
    value = raw.strip()
    lowered = value.lower()
    if lowered in _FALSY:
        return None
    if lowered in _TRUTHY:
        return DEFAULT_HEAVY_LOCK
    return value


def _locked_file_is_current(fd: int, path: str) -> bool:
    """Return True while ``path`` still names the file that is open as ``fd``."""
    try:
        current = os.stat(path)
    except FileNotFoundError:
        return False
    opened = os.fstat(fd)
    return (current.st_dev, current.st_ino) == (opened.st_dev, opened.st_ino)


def _acquire(path: str) -> int:
    """Return a descriptor holding an exclusive lock on the file at ``path``."""
    for _ in range(_MAX_ACQUIRE_ATTEMPTS):
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o644)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                if exc.errno in (errno.EACCES, errno.EAGAIN):
                    raise LockBusy(path) from exc
                raise
            if _locked_file_is_current(fd, path):
                return fd
        except BaseException:
            os.close(fd)
            raise
        # The file was removed or replaced while the lock was taken, so this
        # lock sits on an orphaned inode that no other job can contend with.
        # Release it and retry on the file the path names now.
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    raise LockReplaced(path)


@contextmanager
def file_lock(path: str):
    """Hold an exclusive advisory lock on ``path``.

    Raises :class:`LockBusy` when another holder has the lock, or
    :class:`LockReplaced` when the lock file keeps being removed or replaced
    while the lock is being taken.
    """
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    fd = _acquire(path)
    try:
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

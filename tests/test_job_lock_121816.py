"""Offline tests for stale-lock handling in the advisory job lock.

``job_lock`` relies on the kernel ``flock`` alone: the OS releases a crashed
holder's lock, nothing expires a lock by wall-clock time, and the lock file is
never removed or rewritten. These tests pin that behaviour so recovering a
leftover lock can never displace an active holder.
"""

import errno
import fcntl
import os
import selectors
import subprocess
import sys
import time
from unittest.mock import patch

import pytest

import job_lock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_HOLDER_TIMEOUT = 30

# A separate process that takes the lock, reports it, and then waits until it
# is killed, like a job that crashes while holding the lock.
_HOLDER_SCRIPT = """
import sys
import time

import job_lock

with job_lock.file_lock(sys.argv[1]):
    print("LOCKED", flush=True)
    time.sleep(120)
"""


def _start_holder(path: str) -> subprocess.Popen:
    """Run a child process that holds the lock on ``path`` until killed."""
    holder = subprocess.Popen(
        [sys.executable, "-c", _HOLDER_SCRIPT, path],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONPATH": REPO_ROOT},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    with selectors.DefaultSelector() as ready:
        ready.register(holder.stdout, selectors.EVENT_READ)
        reported = bool(ready.select(_HOLDER_TIMEOUT))
    line = holder.stdout.readline() if reported else ""
    if line.strip() != "LOCKED":
        holder.kill()
        holder.wait(timeout=_HOLDER_TIMEOUT)
        pytest.fail(
            f"holder did not lock {path!r}: stdout={line!r} "
            f"stderr={holder.stderr.read()!r}"
        )
    return holder


def _assert_locked(path: str) -> None:
    """Check that a fresh descriptor cannot lock ``path`` without blocking."""
    fd = os.open(path, os.O_RDWR)
    try:
        with pytest.raises(OSError) as info:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert info.value.errno in (errno.EACCES, errno.EAGAIN)
    finally:
        os.close(fd)


class TestCrashedHolder:
    def test_lock_is_released_when_holder_is_killed(self, tmp_path):
        path = str(tmp_path / "crashed.lock")
        holder = _start_holder(path)
        leftover_inode = os.stat(path).st_ino
        try:
            with (
                pytest.raises(job_lock.LockBusy) as info,
                job_lock.file_lock(path),
            ):
                pytest.fail("lock body ran while the holder was alive")
            assert info.value.path == path
        finally:
            holder.kill()
            holder.wait(timeout=_HOLDER_TIMEOUT)

        # The leftover file is reused in place: same inode, nothing to clean up.
        with job_lock.file_lock(path):
            _assert_locked(path)
        assert os.stat(path).st_ino == leftover_inode

    def test_leftover_file_content_is_ignored_and_kept(self, tmp_path):
        path = tmp_path / "leftover.lock"
        # A PID-style note left by another tool is not parsed or trusted.
        path.write_text("12345\n", encoding="utf-8")
        leftover_inode = path.stat().st_ino

        with job_lock.file_lock(str(path)):
            _assert_locked(str(path))

        assert path.stat().st_ino == leftover_inode
        assert path.read_text(encoding="utf-8") == "12345\n"


class TestActiveHolder:
    def test_failed_acquisition_leaves_holder_locked(self, tmp_path):
        path = str(tmp_path / "contended.lock")
        with job_lock.file_lock(path):
            for _ in range(2):
                with (
                    pytest.raises(job_lock.LockBusy),
                    job_lock.file_lock(path),
                ):
                    pytest.fail("lock body ran behind a live holder")
            _assert_locked(path)

    def test_holder_with_old_lock_file_is_not_displaced(self, tmp_path):
        path = str(tmp_path / "old.lock")
        with job_lock.file_lock(path):
            # A forward clock jump (or a long job) makes the file look decades
            # old. Age is never a reason to take a lock from a live holder.
            os.utime(path, (0, 0))
            with pytest.raises(job_lock.LockBusy), job_lock.file_lock(path):
                pytest.fail("lock body ran behind a live holder")
            _assert_locked(path)

        # Once the holder exits, the same old file is locked again as-is.
        with job_lock.file_lock(path):
            pass
        assert os.stat(path).st_mtime == 0

    def test_unheld_lock_file_with_future_timestamp_is_acquired(self, tmp_path):
        path = str(tmp_path / "future.lock")
        with job_lock.file_lock(path):
            pass
        # A backward clock jump leaves a released lock file dated in the
        # future. A fresh timestamp must not make it look held.
        future = time.time() + 10 * 365 * 24 * 60 * 60
        os.utime(path, (future, future))
        leftover_inode = os.stat(path).st_ino

        with job_lock.file_lock(path):
            _assert_locked(path)

        assert os.stat(path).st_ino == leftover_inode


class TestReplacedLockFile:
    def test_lock_file_replaced_during_acquisition_is_retried(self, tmp_path):
        path = str(tmp_path / "replaced.lock")
        real_open = os.open
        replaced_inodes = []

        def open_then_replace(target, *args, **kwargs):
            fd = real_open(target, *args, **kwargs)
            if target == path and not replaced_inodes:
                replaced_inodes.append(os.fstat(fd).st_ino)
                # Something replaces the lock file while a job is taking it.
                os.unlink(target)
                os.close(real_open(target, os.O_CREAT | os.O_RDWR, 0o644))
            return fd

        with (
            patch("job_lock.os.open", side_effect=open_then_replace),
            job_lock.file_lock(path),
        ):
            # The lock moved to the file now at the path, so another
            # descriptor is still rejected instead of running alongside.
            _assert_locked(path)

        assert len(replaced_inodes) == 1
        assert os.stat(path).st_ino != replaced_inodes[0]

    def test_lock_file_removed_on_every_attempt_raises_lock_replaced(self, tmp_path):
        path = str(tmp_path / "churned.lock")
        real_open = os.open
        opens = []

        def open_then_remove(target, *args, **kwargs):
            fd = real_open(target, *args, **kwargs)
            opens.append(target)
            os.unlink(target)
            return fd

        with (
            patch("job_lock.os.open", side_effect=open_then_remove) as open_mock,
            pytest.raises(job_lock.LockReplaced) as info,
            job_lock.file_lock(path),
        ):
            pytest.fail("lock body ran on an orphaned lock file")

        assert info.value.path == path
        assert str(info.value) == f"lock file replaced while acquiring: {path}"
        assert not isinstance(info.value, job_lock.LockBusy)
        assert opens == [path] * job_lock._MAX_ACQUIRE_ATTEMPTS
        assert open_mock.call_count == len(opens)
        assert not os.path.exists(path)

    def test_busy_lock_is_reported_without_retry(self, tmp_path):
        path = str(tmp_path / "busy.lock")
        busy = OSError(errno.EAGAIN, "lock busy")

        with (
            patch("job_lock.fcntl.flock", side_effect=busy) as flock_mock,
            pytest.raises(job_lock.LockBusy),
            job_lock.file_lock(path),
        ):
            pytest.fail("lock body ran")

        # Contention is a live holder, not a leftover file: never retried.
        assert flock_mock.call_count == 1


class TestLockDescriptor:
    def test_lock_descriptor_is_close_on_exec(self, tmp_path):
        path = str(tmp_path / "inherit.lock")
        real_open = os.open
        lock_fds = []

        def record_open(target, *args, **kwargs):
            fd = real_open(target, *args, **kwargs)
            if target == path:
                lock_fds.append(fd)
            return fd

        with (
            patch("job_lock.os.open", side_effect=record_open),
            job_lock.file_lock(path),
        ):
            # A spawned child must not inherit the lock, or it could keep
            # the lock held after the crashed holder is gone.
            assert len(lock_fds) == 1
            assert not os.get_inheritable(lock_fds[0])

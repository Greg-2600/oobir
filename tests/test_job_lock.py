"""Offline deterministic tests for the advisory file-lock helpers."""

import errno
import fcntl
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

import job_lock

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestLockPaths:
    def test_sync_lock_defaults_to_temp_directory(self):
        with patch.dict(os.environ, {}, clear=True):
            assert job_lock.sync_lock_path() == job_lock.DEFAULT_SYNC_LOCK

    def test_sync_lock_uses_environment_override(self):
        with patch.dict(os.environ, {"OOBIR_SYNC_LOCK": "/custom/sync.lock"}):
            assert job_lock.sync_lock_path() == "/custom/sync.lock"

    def test_heavy_lock_is_disabled_when_unset(self):
        with patch.dict(os.environ, {}, clear=True):
            assert job_lock.heavy_lock_path() is None

    @pytest.mark.parametrize("value", ["", "0", "false", "FALSE", " no ", "off", "OFF"])
    def test_heavy_lock_falsy_values_disable_the_shared_lock(self, value):
        with patch.dict(os.environ, {"OOBIR_HEAVY_JOB_LOCK": value}):
            assert job_lock.heavy_lock_path() is None

    @pytest.mark.parametrize("value", ["1", "true", "TRUE", " yes ", "on", "ON"])
    def test_heavy_lock_truthy_values_use_the_default_path(self, value):
        with patch.dict(os.environ, {"OOBIR_HEAVY_JOB_LOCK": value}):
            assert job_lock.heavy_lock_path() == job_lock.DEFAULT_HEAVY_LOCK

    def test_heavy_lock_accepts_an_explicit_path(self):
        env = {"OOBIR_HEAVY_JOB_LOCK": "/custom/heavy.lock"}
        with patch.dict(os.environ, env):
            assert job_lock.heavy_lock_path() == "/custom/heavy.lock"


class TestFileLock:
    def test_creates_parent_directories_and_releases_lock(self, tmp_path):
        path = tmp_path / "nested" / "directory" / "job.lock"

        with job_lock.file_lock(str(path)):
            assert path.is_file()
            other_fd = os.open(str(path), os.O_RDWR)
            try:
                with pytest.raises(OSError) as info:
                    fcntl.flock(other_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                assert info.value.errno in (errno.EACCES, errno.EAGAIN)
            finally:
                os.close(other_fd)

        with job_lock.file_lock(str(path)):
            pass

    @pytest.mark.parametrize("busy_errno", [errno.EACCES, errno.EAGAIN])
    def test_contention_raises_lock_busy(self, tmp_path, busy_errno):
        path = str(tmp_path / "contended.lock")
        busy = OSError(busy_errno, "lock busy")

        with (
            patch("job_lock.fcntl.flock", side_effect=busy) as flock_mock,
            pytest.raises(job_lock.LockBusy) as info,
            job_lock.file_lock(path),
        ):
            pytest.fail("lock body ran")

        flock_mock.assert_called_once()
        assert info.value.path == path
        assert str(info.value) == f"lock already held: {path}"

    def test_unexpected_flock_error_is_reraised(self, tmp_path):
        path = str(tmp_path / "unexpected.lock")
        failure = OSError(errno.EINVAL, "invalid argument")

        with (
            patch("job_lock.fcntl.flock", side_effect=failure),
            pytest.raises(OSError) as info,
            job_lock.file_lock(path),
        ):
            pytest.fail("lock body ran")

        assert info.value.errno == errno.EINVAL

    def test_lock_is_released_when_the_body_raises(self, tmp_path):
        path = str(tmp_path / "error.lock")

        with pytest.raises(ValueError), job_lock.file_lock(path):
            raise ValueError("job failed")

        # The failed job must not leave the lock behind.
        with job_lock.file_lock(path):
            pass

    def test_non_owner_unlock_does_not_release_the_owner_lock(self, tmp_path):
        path = str(tmp_path / "nonowner.lock")

        with job_lock.file_lock(path):
            other_fd = os.open(path, os.O_RDWR)
            try:
                # Unlocking from a descriptor that does not hold the lock is a
                # no-op: the owner keeps the lock.
                fcntl.flock(other_fd, fcntl.LOCK_UN)
                with pytest.raises(OSError) as info:
                    fcntl.flock(other_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                assert info.value.errno in (errno.EACCES, errno.EAGAIN)
            finally:
                os.close(other_fd)

        with job_lock.file_lock(path):
            pass

    def test_second_acquisition_in_the_same_process_raises_lock_busy(self, tmp_path):
        path = str(tmp_path / "concurrent.lock")

        with job_lock.file_lock(path):
            with (
                pytest.raises(job_lock.LockBusy) as info,
                job_lock.file_lock(path),
            ):
                pytest.fail("second lock body ran")
            assert info.value.path == path

        with job_lock.file_lock(path):
            pass


class TestStaleLocks:
    """A crashed or foreign lock holder must not wedge the lock file."""

    @staticmethod
    def _run_child(code: str, *args: str) -> subprocess.CompletedProcess:
        """Run ``code`` in a fresh interpreter rooted at the repository."""
        return subprocess.run(
            [sys.executable, "-c", code, *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_crashed_holder_leaves_no_stale_lock(self, tmp_path):
        path = str(tmp_path / "crashed.lock")
        script = (
            "import fcntl, os, sys\n"
            "fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o644)\n"
            "fcntl.flock(fd, fcntl.LOCK_EX)\n"
            "os._exit(9)\n"
        )

        result = self._run_child(script, path)

        assert result.returncode == 9, result.stderr
        # The OS releases the flock when the crashing process exits.
        with job_lock.file_lock(path):
            pass

    def test_lock_held_by_another_process_raises_lock_busy(self, tmp_path):
        path = str(tmp_path / "foreign.lock")
        script = (
            "import fcntl, os, sys\n"
            "fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o644)\n"
            "try:\n"
            "    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            "except OSError as exc:\n"
            "    print(exc.errno)\n"
            "else:\n"
            "    print(0)\n"
        )

        with job_lock.file_lock(path):
            result = self._run_child(script, path)

        assert result.returncode == 0, result.stderr
        assert int(result.stdout.strip()) in (errno.EACCES, errno.EAGAIN)

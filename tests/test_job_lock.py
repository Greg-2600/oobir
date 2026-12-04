"""Offline deterministic tests for the advisory file-lock helpers."""

import errno
import fcntl
import os
from unittest.mock import patch

import pytest

import job_lock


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

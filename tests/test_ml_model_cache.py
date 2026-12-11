"""Offline tests for the in-process predictor load cache.

Every prediction route loads the same joblib artifact. Deserializing it once
per request (and once per symbol in ``/api/batch/predict``) spent CPU and
allocated a fresh copy of the estimator for every call. These tests pin the
cache behaviour: repeated reads reuse one object, an updated artifact is
reloaded, and a missing file still raises.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import joblib

from ml import model


def _write_artifact(path: Path, version: str = "1.0.0") -> None:
    """Write a minimal, picklable predictor artifact without training."""
    joblib.dump(
        {
            "estimator": {"placeholder": True},
            "feature_names": ["ret_1"],
            "classes": ["UP", "DOWN"],
            "meta": {"model_version": version},
        },
        path,
    )


class TestPredictorLoadCache(unittest.TestCase):
    def setUp(self):
        model.clear_load_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "model.joblib"
        _write_artifact(self.path)

    def tearDown(self):
        model.clear_load_cache()
        self.tmp.cleanup()

    def test_repeated_loads_deserialize_only_once(self):
        with patch.object(model.joblib, "load", wraps=model.joblib.load) as mocked_load:
            first = model.Predictor.load(str(self.path))
            second = model.Predictor.load(str(self.path))

        self.assertIs(first, second)
        self.assertEqual(mocked_load.call_count, 1)

    def test_batch_style_loads_are_bounded_to_one_deserialization(self):
        with patch.object(model.joblib, "load", wraps=model.joblib.load) as mocked_load:
            predictors = [model.Predictor.load(str(self.path)) for _ in range(50)]

        self.assertEqual(mocked_load.call_count, 1)
        self.assertTrue(all(p is predictors[0] for p in predictors))

    def test_updated_artifact_is_reloaded(self):
        first = model.Predictor.load(str(self.path))
        _write_artifact(self.path, version="2.0.0")
        # Force a distinct mtime even on filesystems with coarse timestamps.
        stat = self.path.stat()
        os.utime(self.path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))

        second = model.Predictor.load(str(self.path))

        self.assertIsNot(first, second)
        self.assertEqual(second.meta["model_version"], "2.0.0")

    def test_clear_load_cache_forces_a_reload(self):
        first = model.Predictor.load(str(self.path))
        model.clear_load_cache()
        second = model.Predictor.load(str(self.path))

        self.assertIsNot(first, second)

    def test_cache_evicts_the_least_recently_used_artifact(self):
        paths = [
            Path(self.tmp.name) / f"model_{index}.joblib"
            for index in range(model._LOAD_CACHE_MAX + 2)
        ]
        for path in paths:
            _write_artifact(path)

        for path in paths[: model._LOAD_CACHE_MAX]:
            model.Predictor.load(str(path))
        # Refresh the oldest entry so the next insert evicts the one after it.
        model.Predictor.load(str(paths[0]))
        for path in paths[model._LOAD_CACHE_MAX :]:
            model.Predictor.load(str(path))

        self.assertEqual(len(model._LOAD_CACHE), model._LOAD_CACHE_MAX)
        cached_keys = set(model._LOAD_CACHE)
        self.assertIn(model._load_cache_key(str(paths[0])), cached_keys)
        self.assertNotIn(model._load_cache_key(str(paths[1])), cached_keys)
        self.assertNotIn(model._load_cache_key(str(paths[2])), cached_keys)
        self.assertIn(model._load_cache_key(str(paths[-1])), cached_keys)

    def test_missing_artifact_still_raises(self):
        with self.assertRaises(FileNotFoundError):
            model.Predictor.load(str(Path(self.tmp.name) / "missing.joblib"))


if __name__ == "__main__":
    unittest.main()

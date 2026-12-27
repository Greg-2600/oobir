"""Offline edge-case tests for ml.registry not covered by test_ml_registry.py."""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ml import config, registry


class FakePredictor:
    """Minimal stand-in exposing the attributes the registry reads."""

    def __init__(self, version="1.0.0", **meta):
        self.meta = {"model_version": version, **meta} if version else dict(meta)
        self.classes = ["UP", "DOWN"]


class BarePredictor:
    """Stand-in exposing none of the attributes the registry reads."""


class NoneMetaPredictor:
    """Stand-in whose ``meta`` is ``None`` instead of a mapping."""

    def __init__(self):
        self.meta = None
        self.classes = ["UP"]


class AttrVersionPredictor:
    """Stand-in whose ``version`` attribute should shadow ``meta``."""

    def __init__(self):
        self.version = "2.0.0"
        self.meta = {"model_version": "1.0.0"}
        self.classes = ["UP"]


class MetaOnlyPredictor:
    """Stand-in without a ``version`` attribute, relying on ``meta``."""

    def __init__(self):
        self.meta = {"model_version": "3.0.0"}
        self.classes = ()


class TestEmptyRegistryFile(unittest.TestCase):
    """A valid registry file holding no models behaves like a missing one."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name

    def _write_registry(self, payload):
        with open(registry.registry_path(self.root), "w", encoding="utf-8") as fh:
            json.dump(payload, fh)

    def test_load_preserves_schema_and_empty_models(self):
        self._write_registry({"schema_version": registry.SCHEMA_VERSION, "models": []})

        data = registry.load_registry(self.root)

        self.assertEqual(data["schema_version"], registry.SCHEMA_VERSION)
        self.assertEqual(data["models"], [])

    def test_load_keeps_unknown_fields(self):
        self._write_registry({"schema_version": 0, "models": [], "note": "kept"})

        data = registry.load_registry(self.root)

        self.assertEqual(data["note"], "kept")
        self.assertEqual(data["schema_version"], 0)

    def test_read_queries_are_empty(self):
        self._write_registry({"schema_version": registry.SCHEMA_VERSION, "models": []})

        self.assertEqual(registry.list_models(self.root), [])
        self.assertIsNone(registry.latest_model(self.root))
        self.assertIsNone(registry.find_model("9.9.9", self.root))

    def test_register_appends_to_empty_registry(self):
        self._write_registry({"schema_version": registry.SCHEMA_VERSION, "models": []})
        artifact = os.path.join(self.root, "model.joblib")
        with open(artifact, "w", encoding="utf-8") as fh:
            fh.write("artifact")

        entry = registry.register_model(
            FakePredictor(version="1.0.0"), artifact, self.root
        )

        self.assertEqual(registry.list_models(self.root), [entry])


class TestNonDictRegistryPayload(unittest.TestCase):
    """Top-level JSON that is not an object falls back to an empty registry."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name

    def _write_registry(self, payload):
        with open(registry.registry_path(self.root), "w", encoding="utf-8") as fh:
            json.dump(payload, fh)

    def test_load_returns_empty_registry(self):
        for payload in (["models"], "registry", 7, None, True):
            with self.subTest(payload=payload):
                self._write_registry(payload)
                self.assertEqual(
                    registry.load_registry(self.root),
                    {"schema_version": registry.SCHEMA_VERSION, "models": []},
                )

    def test_read_queries_are_empty(self):
        self._write_registry([])

        self.assertEqual(registry.list_models(self.root), [])
        self.assertIsNone(registry.latest_model(self.root))
        self.assertIsNone(registry.find_model("1.0.0", self.root))


class TestRegistryDirectoryDefaults(unittest.TestCase):
    """Calls without an explicit directory fall back to ``config.MODEL_DIR``."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name

    def _artifact(self, name="model.joblib"):
        path = os.path.join(self.root, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("artifact")
        return path

    def test_registry_path_defaults_to_model_dir(self):
        with patch.object(config, "MODEL_DIR", self.root):
            self.assertEqual(
                registry.registry_path(),
                os.path.join(self.root, registry.REGISTRY_FILENAME),
            )

    def test_load_uses_default_directory(self):
        with patch.object(config, "MODEL_DIR", self.root):
            self.assertEqual(registry.load_registry()["models"], [])

    def test_register_without_directory_writes_beside_artifact(self):
        artifact = self._artifact("nested-model.joblib")

        entry = registry.register_model(FakePredictor(version="1.0.0"), artifact)

        self.assertEqual(entry["artifact"], "nested-model.joblib")
        self.assertEqual(registry.list_models(self.root), [entry])


class TestRegisterWrites(unittest.TestCase):
    """Registration handles fresh directories and paths robustly."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name

    def _artifact(self, name="model.joblib"):
        path = os.path.join(self.root, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("artifact")
        return path

    def test_register_creates_missing_directory(self):
        fresh = os.path.join(self.root, "fresh", "nested")

        registry.register_model(FakePredictor(version="1.0.0"), self._artifact(), fresh)

        self.assertTrue(os.path.isfile(registry.registry_path(fresh)))
        self.assertEqual(len(registry.list_models(fresh)), 1)

    def test_register_resolves_relative_artifact_path(self):
        self._artifact()
        with patch.object(registry.os, "getcwd", return_value=self.root):
            entry = registry.register_model(
                FakePredictor(version="1.0.0"), "model.joblib"
            )

        self.assertEqual(entry["artifact"], "model.joblib")
        self.assertEqual(registry.list_models(self.root), [entry])
        self.assertTrue(os.path.isfile(registry.model_path(entry, self.root)))

    def test_register_leaves_no_temp_file(self):
        registry.register_model(
            FakePredictor(version="1.0.0"), self._artifact(), self.root
        )

        self.assertFalse(os.path.exists(registry.registry_path(self.root) + ".tmp"))


class TestEntryAttributeFallbacks(unittest.TestCase):
    """Entries tolerate predictors with missing or empty attributes."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name

    def _artifact(self):
        path = os.path.join(self.root, "model.joblib")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("artifact")
        return path

    def test_bare_predictor_uses_defaults(self):
        entry = registry.register_model(BarePredictor(), self._artifact(), self.root)

        self.assertEqual(entry["version"], config.MODEL_VERSION)
        self.assertEqual(entry["classes"], [])
        self.assertIsNone(entry["model_name"])
        self.assertIsNone(entry["trained_on"])
        self.assertIsNone(entry["horizon_days"])
        self.assertIsNone(entry["margin"])
        self.assertIsNone(entry["rows"])

    def test_none_meta_falls_back_to_empty(self):
        entry = registry.register_model(
            NoneMetaPredictor(), self._artifact(), self.root
        )

        self.assertEqual(entry["version"], config.MODEL_VERSION)
        self.assertEqual(entry["classes"], ["UP"])
        self.assertIsNone(entry["model_name"])

    def test_version_attribute_shadows_meta(self):
        entry = registry.register_model(
            AttrVersionPredictor(), self._artifact(), self.root
        )

        self.assertEqual(entry["version"], "2.0.0")

    def test_meta_model_version_used_without_version_attribute(self):
        entry = registry.register_model(
            MetaOnlyPredictor(), self._artifact(), self.root
        )

        self.assertEqual(entry["version"], "3.0.0")
        self.assertEqual(entry["classes"], [])


class TestListModelsReadPathEdges(unittest.TestCase):
    """list_models and friends tolerate unreadable or sparse entries."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name

    def _write_models(self, models):
        with open(registry.registry_path(self.root), "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 1, "models": models}, fh)

    def test_non_dict_entries_are_skipped_on_read(self):
        self._write_models(["bogus", {"version": "1.0.0", "artifact": "a.joblib"}])

        models = registry.list_models(self.root)

        self.assertEqual([m["version"] for m in models], ["1.0.0"])

    def test_entries_without_timestamp_sort_last(self):
        self._write_models(
            [
                {"version": "1.0.0", "artifact": "a.joblib"},
                {"version": "2.0.0", "artifact": "b.joblib", "registered_at": "t2"},
                {"version": "3.0.0", "artifact": "c.joblib"},
            ]
        )

        versions = [m["version"] for m in registry.list_models(self.root)]

        self.assertEqual(versions, ["2.0.0", "1.0.0", "3.0.0"])

    def test_latest_model_skips_non_dict_entries(self):
        self._write_models([3, None])

        self.assertIsNone(registry.latest_model(self.root))

    def test_latest_model_returns_only_dict_entry(self):
        self._write_models(["bogus", {"version": "1.0.0", "artifact": "a.joblib"}])

        self.assertEqual(registry.latest_model(self.root)["artifact"], "a.joblib")

    def test_find_model_prefers_newest_duplicate_version(self):
        self._write_models(
            [
                {"version": "1.0.0", "artifact": "old.joblib", "registered_at": "t1"},
                {"version": "1.0.0", "artifact": "new.joblib", "registered_at": "t2"},
            ]
        )

        self.assertEqual(
            registry.find_model("1.0.0", self.root)["artifact"], "new.joblib"
        )


if __name__ == "__main__":
    unittest.main()

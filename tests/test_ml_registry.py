"""Offline tests for the persisted ML model registry."""

import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ml import model, registry, train


class FakePredictor:
    """Minimal stand-in exposing the attributes the registry reads."""

    def __init__(self, version="1.0.0", **meta):
        self.meta = {"model_version": version, **meta}
        self.classes = ["UP", "DOWN"]

    @property
    def version(self):
        return self.meta.get("model_version")


class TestRegistryFile(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name

    def _artifact(self, name="model.joblib"):
        path = os.path.join(self.root, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("artifact")
        return path

    def test_missing_registry_is_empty(self):
        self.assertEqual(registry.load_registry(self.root)["models"], [])
        self.assertIsNone(registry.latest_model(self.root))
        self.assertIsNone(registry.find_model("1.0.0", self.root))

    def test_corrupt_registry_is_empty(self):
        with open(registry.registry_path(self.root), "w", encoding="utf-8") as fh:
            fh.write("{not valid json")
        self.assertEqual(registry.load_registry(self.root)["models"], [])

    def test_non_list_models_is_empty(self):
        with open(registry.registry_path(self.root), "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 1, "models": {"bad": True}}, fh)
        self.assertEqual(registry.load_registry(self.root)["models"], [])

    def test_register_model_writes_entry(self):
        artifact = self._artifact()
        predictor = FakePredictor(
            version="2.3.4",
            model_name="logistic",
            trained_on="2026-01-01T00:00:00+00:00",
            horizon_days=5,
            margin=0.01,
            rows=123,
        )

        entry = registry.register_model(predictor, artifact, self.root)

        self.assertEqual(entry["artifact"], "model.joblib")
        self.assertEqual(entry["version"], "2.3.4")
        self.assertEqual(entry["model_name"], "logistic")
        self.assertEqual(entry["horizon_days"], 5)
        self.assertEqual(entry["margin"], 0.01)
        self.assertEqual(entry["rows"], 123)
        self.assertEqual(entry["classes"], ["UP", "DOWN"])
        self.assertTrue(os.path.exists(registry.registry_path(self.root)))

        stored = registry.load_registry(self.root)
        self.assertEqual(stored["schema_version"], registry.SCHEMA_VERSION)
        self.assertEqual(stored["models"], [entry])

    def test_register_replaces_same_artifact(self):
        artifact = self._artifact()
        first = FakePredictor(version="1.0.0")
        second = FakePredictor(version="2.0.0")

        with patch.object(registry, "_now", side_effect=["t1", "t2"]):
            registry.register_model(first, artifact, self.root)
            registry.register_model(second, artifact, self.root)

        models = registry.list_models(self.root)
        self.assertEqual(len(models), 1)
        self.assertEqual(models[0]["version"], "2.0.0")

    def test_register_missing_artifact_raises(self):
        with self.assertRaises(FileNotFoundError):
            registry.register_model(
                FakePredictor(), os.path.join(self.root, "missing.joblib"), self.root
            )

    def test_list_models_is_newest_first(self):
        with patch.object(registry, "_now", side_effect=["t1", "t2"]):
            registry.register_model(
                FakePredictor(version="1.0.0"),
                self._artifact("model-1.joblib"),
                self.root,
            )
            registry.register_model(
                FakePredictor(version="2.0.0"),
                self._artifact("model-2.joblib"),
                self.root,
            )

        versions = [m["version"] for m in registry.list_models(self.root)]
        self.assertEqual(versions, ["2.0.0", "1.0.0"])

    def test_register_ignores_non_dict_entries(self):
        with open(registry.registry_path(self.root), "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 1, "models": ["bogus", 7]}, fh)

        entry = registry.register_model(
            FakePredictor(version="3.0.0"), self._artifact(), self.root
        )

        self.assertEqual(registry.load_registry(self.root)["models"], [entry])

    def test_find_model_by_version(self):
        with patch.object(registry, "_now", side_effect=["t1", "t2"]):
            registry.register_model(
                FakePredictor(version="1.0.0"),
                self._artifact("model-1.joblib"),
                self.root,
            )
            registry.register_model(
                FakePredictor(version="2.0.0"),
                self._artifact("model-2.joblib"),
                self.root,
            )

        found = registry.find_model("1.0.0", self.root)
        self.assertEqual(found["artifact"], "model-1.joblib")
        self.assertIsNone(registry.find_model("9.9.9", self.root))
        self.assertEqual(registry.find_model(None, self.root)["version"], "2.0.0")

    def test_model_path_resolves_artifact(self):
        entry = {"artifact": "model.joblib"}
        self.assertEqual(
            registry.model_path(entry, self.root),
            os.path.join(self.root, "model.joblib"),
        )
        self.assertIsNone(registry.model_path(None, self.root))
        self.assertIsNone(registry.model_path({}, self.root))


class TestPredictorSaveRegisters(unittest.TestCase):
    def test_save_registers_artifact_and_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            predictor = model.Predictor(
                estimator=object(),
                feature_names=["f1", "f2"],
                classes=["UP", "DOWN"],
                meta={
                    "model_version": "9.9.9",
                    "model_name": "logistic",
                    "trained_on": "2026-02-03T04:05:06+00:00",
                    "horizon_days": 3,
                    "rows": 42,
                },
            )
            artifact = os.path.join(tmp, "model.joblib")

            with patch.object(
                model, "metadata_path", return_value=os.path.join(tmp, "meta.json")
            ):
                saved = predictor.save(artifact)

            self.assertEqual(saved, artifact)
            entry = registry.latest_model(tmp)
            self.assertIsNotNone(entry)
            self.assertEqual(entry["version"], "9.9.9")
            self.assertEqual(entry["model_name"], "logistic")
            self.assertEqual(entry["rows"], 42)
            self.assertEqual(registry.model_path(entry, tmp), artifact)
            self.assertTrue(os.path.exists(registry.model_path(entry, tmp)))


class TestRegistryCLI(unittest.TestCase):
    def _run(self, args):
        output = StringIO()
        with redirect_stdout(output):
            train._cli(args)
        return output.getvalue()

    def test_registry_lists_entries(self):
        entries = [
            {
                "version": "1.2.3",
                "model_name": "hist_gbm",
                "trained_on": "2026-01-01T00:00:00+00:00",
                "artifact": "model.joblib",
            }
        ]
        with patch.object(train.registry, "list_models", return_value=entries):
            output = self._run(["registry"])
        self.assertIn("1.2.3", output)
        self.assertIn("hist_gbm", output)
        self.assertIn("model.joblib", output)

    def test_registry_json_output(self):
        entries = [{"version": "1.2.3", "artifact": "model.joblib"}]
        with patch.object(train.registry, "list_models", return_value=entries):
            output = self._run(["registry", "--json"])
        self.assertEqual(json.loads(output), entries)

    def test_registry_empty_message(self):
        with patch.object(train.registry, "list_models", return_value=[]):
            output = self._run(["registry"])
        self.assertIn("No models registered.", output)


if __name__ == "__main__":
    unittest.main()

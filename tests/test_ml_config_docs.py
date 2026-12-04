"""Offline contract tests for the documented ML environment variables."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = (ROOT / "ml" / "config.py").read_text(encoding="utf-8")
DOCS = {
    "README.md": (ROOT / "README.md").read_text(encoding="utf-8"),
    "docs/ML_PREDICTIONS.md": (ROOT / "docs" / "ML_PREDICTIONS.md").read_text(
        encoding="utf-8"
    ),
    "docs/OPERATIONS.md": (ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8"),
}

ML_ENV = re.compile(r"OOBIR_ML_[A-Z0-9_]+")


class TestMlConfigDocs(unittest.TestCase):
    """Keep the documented ML settings aligned with ml/config.py."""

    def test_code_defines_the_expected_ml_variables(self):
        configured = set(ML_ENV.findall(CONFIG))
        self.assertEqual(len(configured), 10)
        for name in ("OOBIR_ML_HORIZON", "OOBIR_ML_BT_MIN_TRAIN"):
            with self.subTest(name=name):
                self.assertIn(name, configured)

    def test_docs_use_the_real_oobir_ml_prefix(self):
        for path, text in DOCS.items():
            with self.subTest(path=path):
                self.assertNotIn("OOOBIR_", text)

    def test_docs_list_every_configured_ml_variable(self):
        configured = set(ML_ENV.findall(CONFIG))
        for path, text in DOCS.items():
            with self.subTest(path=path):
                self.assertEqual(set(ML_ENV.findall(text)), configured)


if __name__ == "__main__":
    unittest.main()

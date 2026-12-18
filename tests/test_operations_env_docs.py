"""Offline contract test for the documented Ollama environment aliases.

``flow.py`` mirrors the selected Ollama host into ``OLLAMA_URL`` and
``OLLAMA_BASE_URL``. Keep ``docs/OPERATIONS.md`` naming those same variables
instead of the hosted-backend setting ``OOBIR_LLM_BASE_URL``.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OPERATIONS = (ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")


class TestOperationsOllamaAliases(unittest.TestCase):
    """The operations guide describes the aliases the code really sets."""

    def test_operations_lists_flow_ollama_aliases(self):
        self.assertIn(
            "`flow.py` also derives `OLLAMA_URL` and `OLLAMA_BASE_URL` "
            "from the selected",
            OPERATIONS,
        )

    def test_operations_does_not_call_the_alias_oobir_llm_base_url(self):
        self.assertNotIn(
            "`flow.py` also derives `OLLAMA_URL` and `OOBIR_LLM_BASE_URL`",
            OPERATIONS,
        )


if __name__ == "__main__":
    unittest.main()

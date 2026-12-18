"""Offline contract tests for the manual Selenium workflow documentation."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
UI_README = (ROOT / "tests" / "ui" / "README.md").read_text(encoding="utf-8")
WORKFLOW = (ROOT / ".github" / "workflows" / "ui-selenium.yml").read_text(
    encoding="utf-8"
)


class TestSeleniumDocumentation(unittest.TestCase):
    """Keep the Selenium docs matched to the manual workflow and Node tests."""

    def test_ui_selenium_workflow_is_manual_only(self):
        self.assertIn("on:\n  workflow_dispatch:\n", WORKFLOW)
        for trigger in ("  push:", "  pull_request:"):
            self.assertNotIn(trigger, WORKFLOW)

    def test_readme_describes_the_manual_workflow(self):
        self.assertIn("### Manual Browser Smoke Workflow", README)
        self.assertIn("Manual trigger only (`workflow_dispatch`)", README)
        self.assertIn("not a CI gate", README)
        for stale in (
            "Runs on push to `main` and pull requests",
            "CI browser smoke tests",
            "targeted browser smoke tests in CI",
        ):
            with self.subTest(stale=stale):
                self.assertNotIn(stale, README)

    def test_readme_documents_offline_and_manual_mobile_nav_tests(self):
        self.assertIn(
            "**Mobile nav script tests** (`tests/test_nav_mobile.py`)", README
        )
        self.assertIn(
            "**Manual mobile nav UI tests** (`tests/ui/test_nav_mobile.py`)", README
        )
        self.assertIn("python -m pytest tests/test_nav_mobile.py -v", README)
        self.assertIn("python -m pytest tests/ui/test_nav_mobile.py -v", README)
        self.assertTrue((ROOT / "tests" / "test_nav_mobile.py").is_file())
        self.assertTrue((ROOT / "tests" / "ui" / "test_nav_mobile.py").is_file())

    def test_ui_readme_describes_the_manual_workflow(self):
        self.assertIn("## Manual Browser Smoke Workflow", UI_README)
        self.assertIn("Triggered only by `workflow_dispatch`", UI_README)
        self.assertIn("tests/test_nav_mobile.py", UI_README)
        self.assertNotIn("Smoke tests currently gated in CI", UI_README)
        self.assertNotIn("## CI/CD Integration", UI_README)


if __name__ == "__main__":
    unittest.main()

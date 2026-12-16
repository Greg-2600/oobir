"""Offline contract: test paths named in README.md resolve to real files.

Every ``tests/...py`` path mentioned in ``README.md``, whether in a command,
a code span, or a test list, must point to an existing file in the repository.
Renamed or removed test files then fail in the default suite instead of
leaving stale documentation behind.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
_TEST_PATH = re.compile(
    r"(?<![\w./-])tests/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_-][A-Za-z0-9_.-]*\.py\b"
)


def _readme_test_paths(text):
    """Extract unique ``tests/...py`` paths from Markdown text."""
    return sorted(set(_TEST_PATH.findall(text)))


def _missing_test_paths(paths, root=ROOT):
    """Return each path that is not an existing file under ``root``."""
    root = Path(root).resolve()
    missing = []
    for raw in paths:
        candidate = (root / raw).resolve()
        outside_root = candidate != root and root not in candidate.parents
        if outside_root or not candidate.is_file():
            missing.append(raw)
    return missing


def test_every_test_path_named_in_readme_exists():
    text = README.read_text(encoding="utf-8")
    paths = _readme_test_paths(text)

    assert "tests/test_cache_layer.py" in paths
    assert "tests/ui/test_nav_mobile.py" in paths
    assert _missing_test_paths(paths) == []


def test_extractor_finds_paths_in_commands_spans_and_labels():
    text = (
        "Run `pytest tests/test_cache_layer.py::TestMarketAwareCaching -v`.\n"
        "- **Manual UI tests** (`tests/ui/test_ui.py`): browser only.\n"
        "Shell checks stay in `tests/scripts/check.sh`.\n"
        "Trailing path tests/test_foo.py, and repeat tests/test_foo.py.\n"
        "Placeholder notation like tests/...py is not a path.\n"
    )

    assert _readme_test_paths(text) == [
        "tests/test_cache_layer.py",
        "tests/test_foo.py",
        "tests/ui/test_ui.py",
    ]


def test_missing_path_check_reports_missing_files_and_directories(tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_present.py").write_text("", encoding="utf-8")
    (tests / "ui").mkdir()

    assert _missing_test_paths(["tests/test_present.py"], root=tmp_path) == []
    assert _missing_test_paths(
        ["tests/test_present.py", "tests/test_gone.py", "tests/ui"],
        root=tmp_path,
    ) == ["tests/test_gone.py", "tests/ui"]


def test_missing_path_check_rejects_directory_escapes(tmp_path):
    outside = tmp_path.parent / "outside_test_file.py"
    outside.write_text("", encoding="utf-8")

    assert _missing_test_paths(
        ["tests/../outside_test_file.py"], root=tmp_path / "repo"
    ) == ["tests/../outside_test_file.py"]

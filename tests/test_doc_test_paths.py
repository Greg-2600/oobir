"""Offline contract: test paths named in supporting docs resolve to files.

Every ``tests/...py`` path named in ``ROADMAP.md``, ``CHANGELOG.md``,
``AGENTS.md``, ``DEPLOY.md``, ``tests/ui/README.md``, or ``docs/*.md`` must
resolve to an existing test file in the repository. Paths in commands, code
spans, labels, and pytest node ids are covered, while placeholder notation
such as ``tests/...py`` is ignored.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC_FILES = [
    ROOT / "DEPLOY.md",
    ROOT / "ROADMAP.md",
    ROOT / "CHANGELOG.md",
    ROOT / "AGENTS.md",
    ROOT / "tests" / "ui" / "README.md",
    *sorted((ROOT / "docs").glob("*.md")),
]

_TEST_PATH = re.compile(r"(?<![\w./-])tests/[\w./-]+\.py")


def _extract_test_paths(text):
    """Return unique ``tests/...py`` paths in order of first appearance."""
    paths = []
    seen = set()
    for match in _TEST_PATH.finditer(text):
        path = match.group(0)
        if "..." in path or "\u2026" in path:
            continue
        if path not in seen:
            seen.add(path)
            paths.append(path)
    return paths


def _test_path_problems(paths, root):
    """Return a reason for each documented test path that is not a file."""
    root = Path(root).resolve()
    tests_dir = (root / "tests").resolve()
    problems = []
    for raw in paths:
        candidate = (root / raw).resolve()
        if candidate != root and root not in candidate.parents:
            problems.append(f"{raw!r}: path escapes the repository")
            continue
        if tests_dir not in candidate.parents:
            problems.append(f"{raw!r}: path escapes tests/")
            continue
        if not candidate.exists():
            problems.append(f"{raw!r}: target does not exist")
        elif not candidate.is_file():
            problems.append(f"{raw!r}: target is not a file")
    return problems


def _doc_test_path_problems(root, doc_files=None):
    """Return ``file: problem`` entries for every documented test path."""
    root = Path(root).resolve()
    if doc_files is None:
        doc_files = DOC_FILES
    problems = []
    for doc_file in doc_files:
        doc_file = Path(doc_file)
        relative_file = doc_file.resolve().relative_to(root)
        text = doc_file.read_text(encoding="utf-8")
        for problem in _test_path_problems(_extract_test_paths(text), root):
            problems.append(f"{relative_file}: {problem}")
    return problems


def test_doc_files_are_present():
    assert DOC_FILES[0] == ROOT / "DEPLOY.md"
    assert ROOT / "tests" / "ui" / "README.md" in DOC_FILES
    relative = {path.relative_to(ROOT) for path in DOC_FILES}
    expected = {
        Path("DEPLOY.md"),
        Path("ROADMAP.md"),
        Path("CHANGELOG.md"),
        Path("AGENTS.md"),
        Path("tests/ui/README.md"),
        Path("docs/OPERATIONS.md"),
        Path("docs/ML_PREDICTIONS.md"),
        Path("docs/MARKET_BRIEFING.md"),
    }
    assert expected <= relative
    assert all(path.is_file() for path in DOC_FILES)


def test_documented_test_paths_resolve_to_files():
    assert _doc_test_path_problems(ROOT) == []


def test_extracts_paths_from_commands_spans_labels_and_node_ids():
    text = (
        "Run `pytest tests/test_alpha.py::TestThing::test_case -v`.\n"
        "See `tests/test_beta.py` and the label tests/ui/test_gamma.py.\n"
        "Ignore mytests/test_other.py, tests/...py, and tests/test_alpha.py again.\n"
    )

    assert _extract_test_paths(text) == [
        "tests/test_alpha.py",
        "tests/test_beta.py",
        "tests/ui/test_gamma.py",
    ]


def test_reports_missing_test_file(tmp_path):
    (tmp_path / "tests").mkdir()

    assert _test_path_problems(["tests/test_missing.py"], tmp_path) == [
        "'tests/test_missing.py': target does not exist"
    ]


def test_reports_directory_named_like_a_test_file(tmp_path):
    (tmp_path / "tests" / "test_folder.py").mkdir(parents=True)

    assert _test_path_problems(["tests/test_folder.py"], tmp_path) == [
        "'tests/test_folder.py': target is not a file"
    ]


def test_rejects_paths_escaping_tests_or_repository(tmp_path):
    outside_tests = tmp_path / "outside.py"
    outside_tests.write_text("", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    outside_repo = tmp_path.parent / "outside_repo.py"
    outside_repo.write_text("", encoding="utf-8")

    assert _test_path_problems(["tests/../outside.py"], tmp_path) == [
        "'tests/../outside.py': path escapes tests/"
    ]
    assert _test_path_problems(["tests/../../outside_repo.py"], tmp_path) == [
        "'tests/../../outside_repo.py': path escapes the repository"
    ]


def test_reports_problems_with_the_document_name(tmp_path):
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_present.py").write_text("", encoding="utf-8")
    doc = tmp_path / "docs" / "GUIDE.md"
    doc.parent.mkdir()
    doc.write_text(
        "Run `tests/test_present.py` or `tests/test_missing.py`.\n",
        encoding="utf-8",
    )

    assert _doc_test_path_problems(tmp_path, [doc]) == [
        "docs/GUIDE.md: 'tests/test_missing.py': target does not exist"
    ]


def test_reports_missing_paths_in_root_docs(tmp_path):
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_present.py").write_text("", encoding="utf-8")
    doc = tmp_path / "ROADMAP.md"
    doc.write_text(
        "See `tests/test_present.py` and `tests/test_missing.py`.\n",
        encoding="utf-8",
    )

    assert _doc_test_path_problems(tmp_path, [doc]) == [
        "ROADMAP.md: 'tests/test_missing.py': target does not exist"
    ]


def test_documented_placeholders_are_ignored(tmp_path):
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_present.py").write_text("", encoding="utf-8")
    doc = tmp_path / "AGENTS.md"
    doc.write_text(
        "Ignore `tests/...py` and tests/\u2026py placeholders, "
        "but check `tests/test_present.py`.\n",
        encoding="utf-8",
    )

    assert _extract_test_paths(doc.read_text(encoding="utf-8")) == [
        "tests/test_present.py"
    ]
    assert _doc_test_path_problems(tmp_path, [doc]) == []

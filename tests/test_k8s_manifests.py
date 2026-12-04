"""Offline checks for the Azure k3s manifests.

These tests only read committed YAML. They never contact a cluster and never
need a real secret.
"""

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
K8S_DIR = REPO_ROOT / "deploy" / "k8s"
APP_IMAGE_DIGEST = (
    "ghcr.io/greg-2600/oobir@sha256:"
    "1d9a2560171f86270fafc8503880c00f9bc8494bc4600983810bcd26ce707ce4"
)
UNPINNED_APP_IMAGE = "ghcr.io/greg-2600/oobir:main"
APP_IMAGE_PATTERN = re.compile(r"ghcr\.io/greg-2600/oobir\S*")


def _read(name):
    return (K8S_DIR / name).read_text(encoding="utf-8")


def _normalized(text):
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


class TestPostgresResources(unittest.TestCase):
    """The raised Postgres budget leaves headroom for a full backfill."""

    def test_memory_request_and_limit(self):
        text = _normalized(_read("postgres.yaml"))
        self.assertIn(
            "resources:\n"
            "requests:\n"
            "cpu: 100m\n"
            "memory: 512Mi\n"
            "limits:\n"
            "cpu: 500m\n"
            "memory: 1Gi\n",
            text,
        )


class TestAppImagePinning(unittest.TestCase):
    """Every oobir app image is pinned by digest, not the main tag."""

    def test_no_manifest_uses_the_unpinned_main_tag(self):
        for path in sorted(K8S_DIR.glob("*.yaml")):
            with self.subTest(file=path.name):
                self.assertNotIn(UNPINNED_APP_IMAGE, _read(path.name))

    def test_expected_workloads_use_the_pinned_digest(self):
        for name in ("app.yaml", "daily-sync.yaml", "web.yaml"):
            with self.subTest(file=name):
                self.assertIn(APP_IMAGE_DIGEST, _read(name))

    def test_all_app_image_references_are_digest_pinned(self):
        for path in sorted(K8S_DIR.glob("*.yaml")):
            text = _read(path.name)
            for match in APP_IMAGE_PATTERN.finditer(text):
                with self.subTest(file=path.name, image=match.group(0)):
                    self.assertEqual(match.group(0), APP_IMAGE_DIGEST)


if __name__ == "__main__":
    unittest.main()

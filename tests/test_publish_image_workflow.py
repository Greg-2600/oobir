"""Offline checks for the "Publish image" workflow.

These tests read the workflow file only. They do not run Docker, log in to
GHCR, pull images, or trigger the workflow.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = (ROOT / ".github" / "workflows" / "publish-image.yml").read_text(
    encoding="utf-8"
)
SETUP_BUILDX = (
    "docker/setup-buildx-action@f87e5991a6d7451dcb8d9637bfbc97413f497069"
)
BUILDKIT_MIRROR = "mirror.gcr.io/moby/buildkit:buildx-stable-1"


def _step(name):
    """Return the workflow text of the step whose ``name:`` is ``name``."""
    start = WORKFLOW.index(f"      - name: {name}\n")
    nxt = WORKFLOW.find("\n      - ", start + 1)
    return WORKFLOW[start:] if nxt == -1 else WORKFLOW[start:nxt]


class TestPublishImageWorkflow(unittest.TestCase):
    """Buildx setup falls back to a mirror when Docker Hub rate-limits it."""

    def test_buildx_setup_keeps_pinned_action_and_tolerates_failure(self):
        step = _step("Set up Docker Buildx")
        self.assertIn(SETUP_BUILDX, step)
        self.assertIn("# v4.4.1", step)
        self.assertIn("id: buildx", step)
        self.assertIn("continue-on-error: true", step)

    def test_buildx_fallback_uses_mirror_buildkit_image(self):
        step = _step("Set up Docker Buildx from mirror")
        self.assertIn("if: steps.buildx.outcome == 'failure'", step)
        self.assertIn("docker buildx create", step)
        self.assertIn("--driver docker-container", step)
        self.assertIn(f"--driver-opt image={BUILDKIT_MIRROR}", step)
        self.assertIn("--use", step)
        self.assertIn("docker buildx inspect --bootstrap", step)

    def test_fallback_runs_only_after_setup_and_before_the_build(self):
        order = [
            WORKFLOW.index("      - name: Set up Docker Buildx\n"),
            WORKFLOW.index("      - name: Set up Docker Buildx from mirror\n"),
            WORKFLOW.index("      - name: Log in to GitHub Container Registry\n"),
            WORKFLOW.index("      - name: Extract image metadata\n"),
            WORKFLOW.index("      - name: Build and push\n"),
        ]
        self.assertEqual(order, sorted(order))

    def test_triggers_permissions_and_push_target_are_unchanged(self):
        self.assertIn("on:\n  push:\n    tags:\n      - \"v*\"\n", WORKFLOW)
        self.assertIn("  workflow_dispatch:\n", WORKFLOW)
        self.assertIn("  contents: read\n  packages: write\n", WORKFLOW)
        self.assertIn("images: ghcr.io/greg-2600/oobir", WORKFLOW)
        self.assertIn("push: true", WORKFLOW)
        self.assertIn("tags: ${{ steps.meta.outputs.tags }}", WORKFLOW)
        self.assertIn("labels: ${{ steps.meta.outputs.labels }}", WORKFLOW)
        self.assertIn("platforms: linux/amd64", WORKFLOW)


if __name__ == "__main__":
    unittest.main()

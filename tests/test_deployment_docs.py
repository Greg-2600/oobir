"""Offline contract tests for the README deployment guidance."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
DEPLOY = (ROOT / "DEPLOY.md").read_text(encoding="utf-8")
AZURE_COMPOSE = (ROOT / "deploy" / "azure-compose" / "README.md").read_text(
    encoding="utf-8"
)


class TestReadmeDeploymentGuidance(unittest.TestCase):
    """Keep the README pointed at the current production deployment paths."""

    def test_readme_links_every_deployment_path(self):
        for link in (
            "[DEPLOY.md](DEPLOY.md)",
            "[docs/AWS_CUTOVER.md](docs/AWS_CUTOVER.md)",
            "[deploy/azure-compose/README.md](deploy/azure-compose/README.md)",
            "[docs/AZURE_K3S.md](docs/AZURE_K3S.md)",
        ):
            with self.subTest(link=link):
                self.assertIn(link, README)

    def test_readme_names_aws_as_default_and_k8s_as_rollback(self):
        self.assertIn("AWS is the default production target", README)
        self.assertIn("`deploy/k8s/` is rollback material", README)
        self.assertIn("2 GiB", README)

    def test_linked_deployment_documents_exist(self):
        for relative in (
            "DEPLOY.md",
            "docs/AWS_CUTOVER.md",
            "deploy/azure-compose/README.md",
            "docs/AZURE_K3S.md",
        ):
            with self.subTest(path=relative):
                self.assertTrue((ROOT / relative).is_file())

    def test_deploy_guide_and_azure_compose_keep_the_rollback_path(self):
        self.assertIn(
            "[deploy/azure-compose/README.md](deploy/azure-compose/README.md)",
            DEPLOY,
        )
        self.assertIn("rollback", DEPLOY.lower())
        self.assertIn("rollback", AZURE_COMPOSE.lower())


if __name__ == "__main__":
    unittest.main()

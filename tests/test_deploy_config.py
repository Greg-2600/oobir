"""Offline checks for the AWS and Azure deploy files.

These tests read the repo and render the Azure overlay. They do not call AWS,
Azure, or GHCR.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
IMAGE = "ghcr.io/greg-2600/oobir@sha256:" + ("ab" * 32)


def _read(path):
    return (REPO_ROOT / path).read_text(encoding="utf-8")


class TestDeployWorkflow(unittest.TestCase):
    """The workflow is manual by default and stores no GitHub secrets."""

    def test_targets_environments_and_gates(self):
        text = _read(".github/workflows/deploy.yml")
        self.assertIn("default: aws", text)
        self.assertIn("- azure", text)
        self.assertIn("dry_run:", text)
        self.assertIn("aws-production", text)
        self.assertIn("azure-production", text)
        self.assertIn('workflows: ["Publish image"]', text)
        self.assertIn("vars.DEPLOY_TARGET == 'aws'", text)
        self.assertIn("vars.DEPLOY_TARGET == 'azure'", text)
        self.assertIn("id-token: write", text)
        self.assertIn("always()", text)
        self.assertNotIn("secrets.", text)
        self.assertNotIn("contents: write", text)
        self.assertNotIn("packages: write", text)
        self.assertNotIn("AZURE_KUBECONFIG", text)

    def test_aws_job_uses_lightsail_oidc(self):
        text = _read(".github/workflows/deploy.yml")
        self.assertIn("aws-actions/configure-aws-credentials@", text)
        self.assertIn("lightsail-ssh-port.sh open", text)
        self.assertIn("lightsail-ssh-port.sh close", text)
        self.assertIn("ssh-deploy.sh", text)


class TestAwsHostFiles(unittest.TestCase):
    """Compose, bootstrap, and the SSH path match the Lightsail plan."""

    def test_env_example_is_names_only(self):
        text = _read("deploy/aws/.env.example")
        self.assertIn("POSTGRES_PASSWORD=", text)
        self.assertIn("OOBIR_API_KEYS=", text)
        self.assertIn("OOBIR_LLM_API_KEY=", text)
        for line in text.splitlines():
            if not line or line.startswith("#"):
                continue
            key, separator, value = line.partition("=")
            self.assertTrue(key)
            self.assertEqual(separator, "=")
            self.assertEqual(value, "")

    def test_compose_keeps_timescale_private(self):
        text = _read("deploy/aws/docker-compose.yml")
        self.assertIn("timescale/timescaledb:latest-pg16", text)
        self.assertIn("caddy:", text)
        self.assertIn("daily-sync:", text)
        self.assertNotIn("5432:5432", text)
        self.assertNotIn("ollama", text.lower())

    def test_remote_deploy_rolls_back_and_prunes(self):
        text = _read("deploy/aws/scripts/remote-deploy.sh")
        self.assertIn("printf '%s\\n' \"deploy: OK\"", text)
        self.assertIn("deploy: rolling back", text)
        self.assertIn("image-history", text)
        self.assertIn("30 3 * * *", text)

    def test_ssh_uses_cert_key_and_one_session(self):
        text = _read("deploy/aws/scripts/ssh-deploy.sh")
        self.assertIn('"certKey"', text)
        self.assertIn('"privateKey"', text)
        self.assertNotIn('"certificate"', text)
        self.assertIn("tar -C", text)
        for line in text.splitlines():
            if line.lstrip().startswith("#"):
                continue
            self.assertNotIn("scp ", line)

    def test_bootstrap_installs_docker_swap_and_documents_ssm(self):
        text = _read("deploy/aws/scripts/bootstrap-host.sh")
        self.assertIn("fallocate -l 2G", text)
        self.assertIn("docker compose version", text)
        self.assertIn("SSM", text)
        self.assertIn("get-instance-access-details", text)

    def test_terraform_is_not_applied(self):
        text = _read("deploy/aws/terraform/main.tf")
        self.assertIn("NOT APPLIED", text)
        self.assertIn("lightsail:GetInstanceAccessDetails", text)
        self.assertIn("lightsail:OpenInstancePublicPorts", text)
        self.assertIn(
            'values   = ["repo:${var.github_repository}:environment:${var.github_environment}"]',
            text,
        )
        variables = _read("deploy/aws/terraform/variables.tf")
        self.assertIn('default     = "small_3_0"', variables)
        self.assertIn('default     = "instance"', variables)
        self.assertIn('"star"', variables)


class TestAzureComposeDeployRecovery(unittest.TestCase):
    """A stale web upstream is recovered with one explicit oobir-web restart."""

    def test_web_health_failure_restarts_web_once_and_retries(self):
        text = _read("deploy/azure-compose/scripts/remote-deploy.sh")
        health_check = (
            'wait_http_200 "http://127.0.0.1:2009/api/health"'
        )
        self.assertEqual(text.count(health_check), 2)
        self.assertEqual(text.count("compose restart web"), 1)
        self.assertIn("restarting oobir-web once", text)
        self.assertIn("oobir-web restarted; retrying web health check", text)

        app_healthy = text.index("\nwait_app_health\n")
        first_check = text.index(health_check)
        restart = text.index("compose restart web")
        second_check = text.index(health_check, first_check + 1)
        self.assertLess(app_healthy, first_check)
        self.assertLess(first_check, restart)
        self.assertLess(restart, second_check)


class TestAzurePath(unittest.TestCase):
    """The Azure overlay updates app workloads and never names Postgres."""

    def test_remote_apply_contract(self):
        text = _read("deploy/azure/scripts/remote-apply.sh")
        self.assertIn("/root/oobir-overlay-backup-", text)
        self.assertIn("/root/oobir-deploy/overlay", text)
        self.assertIn("k3s kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml", text)
        self.assertIn("rollout undo deployment/oobir-app", text)
        self.assertNotIn("rollout undo deployment/oobir-postgres", text)
        for line in text.splitlines():
            if "set image" in line:
                self.assertNotIn("postgres", line)

    def test_role_is_run_command_only(self):
        text = _read("deploy/azure/role.example.json")
        self.assertIn("Microsoft.Compute/virtualMachines/runCommand/action", text)
        self.assertIn("Microsoft.Compute/virtualMachines/read", text)
        self.assertNotIn("Microsoft.Compute/virtualMachines/write", text)

    def test_render_overlay_excludes_postgres(self):
        env = os.environ.copy()
        env["IMAGE_REF"] = IMAGE
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.check_call(
                ["bash", "deploy/azure/scripts/render-overlay.sh", tmp],
                cwd=REPO_ROOT,
                env=env,
            )
            overlay = Path(tmp) / "overlay"
            names = sorted(path.name for path in overlay.iterdir())
            self.assertEqual(
                names,
                ["app.yaml", "daily-sync.yaml", "kustomization.yaml", "web.yaml"],
            )
            for path in overlay.glob("*.yaml"):
                text = path.read_text(encoding="utf-8")
                self.assertNotRegex(
                    text, r"(?m)^[ \t]*name:[ \t]*oobir-postgres[ \t]*$"
                )
                self.assertNotIn("kind: CronJob", text)
                self.assertNotIn("kind: PersistentVolumeClaim", text)
            rendered_app = (overlay / "app.yaml").read_text(encoding="utf-8")
            self.assertIn(IMAGE, rendered_app)
            self.assertNotIn(
                "1d9a2560171f86270fafc8503880c00f9bc8494bc4600983810bcd26ce707ce4",
                rendered_app,
            )
            kustomization = (overlay / "kustomization.yaml").read_text(encoding="utf-8")
            self.assertIn(f"digest: {IMAGE.split('@', 1)[1]}", kustomization)
            self.assertIn(f"# image: {IMAGE}", kustomization)


if __name__ == "__main__":
    unittest.main()

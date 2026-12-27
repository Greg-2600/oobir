"""Offline checks for the Azure Docker Compose production path.

These tests read the repository only. They do not call Azure, Docker, or
GHCR.
"""

import re
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
STACK = REPO_ROOT / "deploy" / "azure-compose"
IMAGE = "ghcr.io/greg-2600/oobir@sha256:" + ("ab" * 32)
ENVSUBST_VAR = re.compile(
    r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))"
)


def _read(path):
    return (REPO_ROOT / path).read_text(encoding="utf-8")


def _yaml(path):
    return yaml.safe_load((REPO_ROOT / path).read_text(encoding="utf-8"))


def _render_with_envsubst_filter(template, env, filter_pattern):
    """Emulate the nginx entrypoint: substitute only names matching the filter."""

    def replace(match):
        name = match.group(1) or match.group(2)
        if re.fullmatch(filter_pattern, name):
            return env.get(name, "")
        return match.group(0)

    return ENVSUBST_VAR.sub(replace, template)


class TestNginxConfigMap(unittest.TestCase):
    """Shared nginx files match the live ConfigMap; Compose adds Docker DNS."""

    def _config_map(self):
        documents = list(yaml.safe_load_all(_read("deploy/k8s/web.yaml")))
        config_map = next(
            doc for doc in documents if doc and doc.get("kind") == "ConfigMap"
        )
        self.assertEqual(config_map["metadata"]["name"], "oobir-web-nginx")
        self.assertEqual(
            set(config_map["data"]),
            {"00-ratelimit.conf", "05-derive-proxy-key.envsh", "default.conf.template"},
        )
        return config_map

    def test_shared_files_match_oobir_web_nginx(self):
        config_map = self._config_map()
        for key in ("00-ratelimit.conf", "05-derive-proxy-key.envsh"):
            with self.subTest(key=key):
                local = (STACK / "nginx" / key).read_bytes()
                self.assertEqual(local, config_map["data"][key].encode("utf-8"))

    def test_compose_template_uses_docker_dns_upstream(self):
        config_map = self._config_map()
        compose = _read("deploy/azure-compose/nginx/default.conf.template")
        kubernetes = config_map["data"]["default.conf.template"]
        self.assertIn("resolver 127.0.0.11 valid=10s ipv6=off;", compose)
        self.assertIn("set $oobir_upstream oobir-app;", compose)
        self.assertNotIn("resolver 127.0.0.11", kubernetes)
        self.assertNotIn("$oobir_upstream", kubernetes)


class TestComposeNginxUpstreamRefresh(unittest.TestCase):
    """The Azure web proxy must resolve oobir-app at request time."""

    def setUp(self):
        self.text = _read("deploy/azure-compose/nginx/default.conf.template")

    def test_uses_docker_embedded_dns_with_short_ttl(self):
        self.assertIn("resolver 127.0.0.11 valid=10s ipv6=off;", self.text)

    def test_proxies_through_a_variable_upstream(self):
        self.assertIn("set $oobir_upstream oobir-app;", self.text)
        self.assertNotRegex(self.text, r"proxy_pass\s+http://oobir-app:2009")
        targets = re.findall(r"proxy_pass\s+([^;]+);", self.text)
        self.assertEqual(len(targets), 6)
        for target in targets:
            with self.subTest(target=target):
                self.assertTrue(
                    target.startswith("http://$oobir_upstream:2009"), target
                )

    def test_preserves_each_location_uri(self):
        self.assertIn("proxy_pass http://$oobir_upstream:2009/api/health;", self.text)
        self.assertIn("proxy_pass http://$oobir_upstream:2009;", self.text)
        self.assertEqual(
            self.text.count("proxy_pass http://$oobir_upstream:2009$request_uri;"),
            4,
        )

    def test_upstream_variable_survives_the_envsubst_filter(self):
        compose = _yaml("deploy/azure-compose/docker-compose.yml")
        compose_filter = compose["services"]["web"]["environment"][
            "NGINX_ENVSUBST_FILTER"
        ]
        self.assertEqual(compose_filter, "^OOBIR_API_KEY$$")
        rendered = _render_with_envsubst_filter(
            self.text,
            {"OOBIR_API_KEY": "dummy-test-api-key"},
            compose_filter.replace("$$", "$"),
        )
        self.assertIn("proxy_set_header X-API-Key dummy-test-api-key;", rendered)
        self.assertNotIn("${OOBIR_API_KEY}", rendered)
        self.assertIn("set $oobir_upstream oobir-app;", rendered)
        self.assertIn("proxy_pass http://$oobir_upstream:2009$request_uri;", rendered)


class TestComposeFile(unittest.TestCase):
    """Project name, pins, limits, and private data paths match the plan."""

    def setUp(self):
        self.compose = _yaml("deploy/azure-compose/docker-compose.yml")
        self.services = self.compose["services"]

    def test_project_and_logging(self):
        self.assertEqual(self.compose["name"], "oobir")
        for name, service in self.services.items():
            with self.subTest(service=name):
                logging = service["logging"]
                self.assertEqual(logging["driver"], "json-file")
                self.assertEqual(logging["options"]["max-size"], "10m")
                self.assertEqual(logging["options"]["max-file"], "3")

    def test_restart_and_memory_limits(self):
        limits = {
            "web-assets": "64m",
            "web": "32m",
            "app": "512m",
            "daily-sync": "256m",
            "postgres": "384m",
            "prometheus": "160m",
            "blackbox": "32m",
        }
        for name, limit in limits.items():
            with self.subTest(service=name):
                self.assertEqual(self.services[name]["mem_limit"], limit)
        for name in self.services:
            with self.subTest(service=name):
                expected = "no" if name == "web-assets" else "unless-stopped"
                self.assertEqual(self.services[name]["restart"], expected)

    def test_images_are_pinned(self):
        # edge-caddy (/opt/edge-proxy) owns TLS and ports 80/443 now.
        self.assertNotIn("caddy", self.services)
        self.assertRegex(
            self.services["web"]["image"], r"^nginx:alpine@sha256:[0-9a-f]{64}$"
        )
        self.assertRegex(
            self.services["prometheus"]["image"],
            r"^prom/prometheus:v3\.16\.0@sha256:[0-9a-f]{64}$",
        )
        self.assertRegex(
            self.services["blackbox"]["image"],
            r"^prom/blackbox-exporter:v0\.30\.0@sha256:[0-9a-f]{64}$",
        )
        self.assertIn("${OOBIR_IMAGE:?", self.services["app"]["image"])
        self.assertIn("${POSTGRES_IMAGE:?", self.services["postgres"]["image"])
        for name, service in self.services.items():
            with self.subTest(service=name):
                self.assertNotIn("latest-pg16", service["image"])

    def test_no_postgres_host_port_and_aliases(self):
        text = _read("deploy/azure-compose/docker-compose.yml")
        self.assertNotIn("5432:5432", text)
        self.assertNotIn("ports", self.services["postgres"])
        self.assertEqual(
            self.services["app"]["networks"]["default"]["aliases"], ["oobir-app"]
        )
        self.assertEqual(
            self.services["postgres"]["networks"]["default"]["aliases"],
            ["oobir-postgres"],
        )

    def test_postgres_bind_mounts_and_health(self):
        volumes = self.services["postgres"]["volumes"]
        self.assertIn(
            "${PGDATA_HOST_DIR:-/opt/oobir/pgdata}:/var/lib/postgresql/data",
            volumes,
        )
        self.assertIn("../../db/init:/docker-entrypoint-initdb.d:ro", volumes)
        self.assertIn("pg_isready", self.services["postgres"]["healthcheck"]["test"][1])

    def test_app_environment_matches_live_k8s(self):
        env = self.services["app"]["environment"]
        self.assertEqual(env["OOBIR_ENV"], "production")
        self.assertEqual(env["OOBIR_AUTH_ENABLED"], "true")
        self.assertEqual(env["OOBIR_AI_ENABLED"], "false")
        self.assertEqual(env["OOBIR_CORS_ORIGINS"], "https://oobir.westcountytech.com")
        self.assertEqual(env["PGHOST"], "oobir-postgres")
        self.assertEqual(env["PGPORT"], "5432")
        self.assertEqual(env["PGDATABASE"], "oobir")
        self.assertEqual(env["PGUSER"], "oobir")
        self.assertEqual(self.services["app"]["dns"], ["8.8.8.8", "8.8.4.4"])
        self.assertIn(
            "/api/health", " ".join(self.services["app"]["healthcheck"]["test"])
        )

    def test_prometheus_and_web_bindings(self):
        self.assertEqual(self.services["web"]["ports"], ["127.0.0.1:2009:80"])
        self.assertEqual(self.services["prometheus"]["ports"], ["127.0.0.1:9090:9090"])
        command = " ".join(self.services["prometheus"]["command"])
        self.assertIn("--storage.tsdb.retention.time=2d", command)
        self.assertIn("--storage.tsdb.retention.size=512MB", command)
        self.assertEqual(
            self.services["prometheus"]["environment"]["GOMEMLIMIT"], "112MiB"
        )
        self.assertIn(
            "/opt/oobir/secrets/netweather-token",
            str(self.services["prometheus"]["volumes"]),
        )

    def test_no_host_ports_80_443_and_web_joins_edge_net(self):
        text = _read("deploy/azure-compose/docker-compose.yml")
        self.assertNotIn('"80:80"', text)
        self.assertNotIn('"443:443"', text)
        self.assertNotIn("oobir-caddy", text)
        web_nets = self.services["web"]["networks"]
        self.assertIn("default", web_nets)
        self.assertEqual(web_nets["edge_net"]["aliases"], ["oobir-web"])
        edge = self.compose["networks"]["edge_net"]
        self.assertTrue(edge["external"])
        self.assertEqual(edge["name"], "edge_net")
        for name, service in self.services.items():
            if name != "web":
                with self.subTest(service=name):
                    self.assertNotIn("edge_net", service.get("networks", {}))

    def test_caddy_volumes_left_for_edge_proxy(self):
        volumes = self.compose["volumes"]
        self.assertNotIn("caddy_data", volumes)
        self.assertNotIn("caddy_config", volumes)

    def test_postgres_small_host_flags(self):
        command = self.services["postgres"]["command"]
        self.assertEqual(command[0], "postgres")
        for flag in (
            "shared_buffers=64MB",
            "work_mem=2MB",
            "max_connections=40",
        ):
            self.assertIn(flag, command)


class TestCaddyFile(unittest.TestCase):
    def test_edge_configuration(self):
        text = _read("deploy/azure-compose/Caddyfile")
        self.assertIn("admin off", text)
        self.assertIn("email greg@westcountytech.com", text)
        self.assertIn("{$OOBIR_DOMAIN:oobir.westcountytech.com}", text)
        self.assertIn("reverse_proxy web:80", text)
        self.assertIn("/opt/edge-proxy/sites.d/10-oobir.caddy", text)
        self.assertIn("encode gzip", text)
        self.assertIn("{$NETWEATHER_DOMAIN:netweather.westcountytech.com}", text)
        self.assertIn("{$NETWEATHER_UPSTREAM:10.240.1.5:2600}", text)
        self.assertNotIn("rate_limit", text)


class TestPrometheus(unittest.TestCase):
    def test_scrape_config(self):
        config = _yaml("deploy/azure-compose/monitoring/prometheus.yml")
        self.assertEqual(config["global"]["scrape_interval"], "30s")
        jobs = {job["job_name"]: job for job in config["scrape_configs"]}
        self.assertEqual(set(jobs), {"prometheus", "netweather", "netweather-healthz"})
        netweather = jobs["netweather"]
        self.assertEqual(netweather["metrics_path"], "/metrics")
        self.assertEqual(netweather["scrape_timeout"], "10s")
        self.assertEqual(netweather["scrape_interval"], "30s")
        self.assertEqual(
            netweather["authorization"]["credentials_file"],
            "/etc/prometheus/secrets/netweather-token",
        )
        static = netweather["static_configs"][0]
        self.assertEqual(static["targets"], ["__NETWEATHER_UPSTREAM__"])
        self.assertEqual(static["labels"], {"namespace": "netweather"})
        healthz = jobs["netweather-healthz"]
        self.assertEqual(healthz["scrape_interval"], "60s")
        self.assertEqual(healthz["metrics_path"], "/probe")
        self.assertEqual(healthz["params"]["module"], ["http_2xx"])
        self.assertEqual(
            healthz["static_configs"][0]["targets"],
            ["http://__NETWEATHER_UPSTREAM__/healthz"],
        )
        self.assertIn(
            {"target_label": "__address__", "replacement": "blackbox:9115"},
            healthz["relabel_configs"],
        )

    def test_rules(self):
        rules = _yaml("deploy/azure-compose/monitoring/rules.yml")["groups"][0]["rules"]
        by_name = {rule["alert"]: rule for rule in rules}
        self.assertEqual(
            by_name["NetweatherDown"]["expr"],
            '(up{job="netweather",namespace="netweather"} == 0) '
            'or absent(up{job="netweather",namespace="netweather"})',
        )
        self.assertEqual(by_name["NetweatherDown"]["for"], "5m")
        self.assertEqual(by_name["NetweatherDown"]["labels"]["severity"], "critical")
        self.assertEqual(
            by_name["NetweatherDown"]["annotations"]["summary"],
            "netweather metrics are missing or the target is down",
        )
        self.assertEqual(
            by_name["NetweatherIncidentsOpenRising"]["expr"],
            "delta(netweather_incidents_open"
            '{job="netweather",namespace="netweather"}[1h]) >= 10',
        )
        self.assertEqual(by_name["NetweatherIncidentsOpenRising"]["for"], "15m")
        self.assertEqual(
            by_name["NetweatherHealthzFailing"]["expr"],
            'probe_success{job="netweather-healthz"} == 0',
        )
        self.assertEqual(by_name["NetweatherHealthzFailing"]["for"], "5m")
        self.assertNotIn("kube_", _read("deploy/azure-compose/monitoring/rules.yml"))

    def test_blackbox_module(self):
        config = _yaml("deploy/azure-compose/monitoring/blackbox.yml")
        self.assertEqual(config["modules"]["http_2xx"]["prober"], "http")


class TestEnvAndDeployFiles(unittest.TestCase):
    def test_env_example_has_no_assignment_lines(self):
        text = _read("deploy/azure-compose/.env.example")
        for name in (
            "POSTGRES_PASSWORD",
            "OOBIR_API_KEYS",
            "OOBIR_LLM_API_KEY",
            "OOBIR_IMAGE",
            "POSTGRES_IMAGE",
        ):
            self.assertIn(name, text)
        for line in text.splitlines():
            if line.strip() and not line.startswith("#"):
                self.assertNotIn("=", line)

    def test_deploy_workflow_uses_compose_path(self):
        text = _read(".github/workflows/deploy.yml")
        self.assertIn("bash deploy/azure-compose/scripts/deploy.sh", text)
        self.assertNotIn("bash deploy/azure/scripts/deploy.sh", text)
        self.assertTrue((REPO_ROOT / "deploy/azure/scripts/deploy.sh").is_file())

    def test_remote_deploy_contract(self):
        text = _read("deploy/azure-compose/scripts/remote-deploy.sh")
        self.assertIn("ghcr\\.io/greg-2600/oobir@sha256:[0-9a-f]{64}", text)
        self.assertIn('env_mode}" != "600', text)
        self.assertIn('"${ROOT}/.env"', text)
        self.assertIn("--env-file", text)
        self.assertIn("--remove-orphans", text)
        self.assertIn("deploy: OK", text)
        self.assertNotIn('cat "${ROOT}/.env"', text)
        self.assertIn("compose restart web", text)
        self.assertIn("restarting oobir-web once", text)

    def test_timer_is_0330_utc(self):
        text = _read("deploy/azure-compose/systemd/oobir-pg-backup.timer")
        self.assertIn("OnCalendar=*-*-* 03:30:00 UTC", text)
        self.assertIn("Persistent=true", text)
        self.assertIn("oobir-pg-backup.service", text)

    def test_backup_script_keeps_fourteen_days(self):
        text = _read("deploy/azure-compose/scripts/pg-backup.sh")
        self.assertIn("pg_dump -U oobir -d oobir -Fc", text)
        self.assertIn("oobir-${stamp}.dump", text)
        self.assertIn("-mtime +14 -delete", text)


if __name__ == "__main__":
    unittest.main()

"""Contract tests for the nginx API key proxy and rate limits.

These tests render the nginx templates with a dummy key and inspect the
Kubernetes, Compose, and static web files. They never need a cluster or a real
secret.
"""

import os
import re
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
TEMPLATE = WEB_DIR / "nginx.conf"
RATE_LIMIT = WEB_DIR / "00-ratelimit.conf"
ENTRYPOINT = WEB_DIR / "05-derive-proxy-key.envsh"
K8S_WEB = REPO_ROOT / "deploy" / "k8s" / "web.yaml"
COMPOSE = REPO_ROOT / "docker-compose.yml"

DUMMY_KEY = "dummy-test-api-key"
LEGACY_TEST_KEY = "test-api-key-12345"

COMPOSE_SERVICE = re.compile(r"^  ([A-Za-z0-9_.-]+):\s*$")
PROXY_TARGET = re.compile(r"proxy_pass\s+http://([^/:\s;]+)(?::(\d+))?")
UPSTREAM_VAR = re.compile(r"set\s+(\$[A-Za-z_][A-Za-z0-9_]*)\s+([A-Za-z0-9_.-]+);")
IPV4 = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")


def _read(path):
    return Path(path).read_text(encoding="utf-8")


def _extract_configmap_entry(text, key):
    """Return a ConfigMap literal block value without needing a YAML parser."""
    lines = text.splitlines()
    pattern = re.compile(r"^\s*" + re.escape(key) + r":\s*\|")
    start = None
    for index, line in enumerate(lines):
        if pattern.match(line):
            start = index + 1
            break
    if start is None:
        return None

    block = []
    indent = None
    for line in lines[start:]:
        if not line.strip():
            block.append("")
            continue
        current_indent = len(line) - len(line.lstrip(" "))
        if indent is None:
            indent = current_indent
        if current_indent < indent:
            break
        block.append(line[indent:])
    return "\n".join(block).rstrip() + "\n"


def _render_with_dummy_key(template):
    """Emulate NGINX_ENVSUBST_FILTER=^OOBIR_API_KEY$ for the template."""
    return template.replace("${OOBIR_API_KEY}", DUMMY_KEY)


def _compose_services(text):
    """Return the service names defined at the top level of ``services:``."""
    services = set()
    in_services = False
    for line in text.splitlines():
        if line.strip() == "services:":
            in_services = True
            continue
        if not in_services:
            continue
        if line and not line.startswith(" "):
            break
        match = COMPOSE_SERVICE.match(line)
        if match:
            services.add(match.group(1))
    return services


class TestNginxTemplates(unittest.TestCase):
    """The rendered API locations inject the key and block writes."""

    def _templates(self):
        k8s_text = _read(K8S_WEB)
        k8s_template = _extract_configmap_entry(k8s_text, "default.conf.template")
        self.assertIsNotNone(k8s_template, "Kubernetes template is missing")
        return {
            "compose": _read(TEMPLATE),
            "kubernetes": k8s_template,
        }

    def test_templates_inject_key_without_leaking_the_variable(self):
        for name, template in self._templates().items():
            with self.subTest(source=name):
                self.assertIn("${OOBIR_API_KEY}", template)
                rendered = _render_with_dummy_key(template)
                self.assertIn(f"proxy_set_header X-API-Key {DUMMY_KEY};", rendered)
                self.assertNotIn("${OOBIR_API_KEY}", rendered)
                self.assertIn("$host", rendered)
                self.assertIn("$remote_addr", rendered)

    def test_templates_return_405_for_non_get_methods(self):
        for name, template in self._templates().items():
            with self.subTest(source=name):
                rendered = _render_with_dummy_key(template)
                method_rule = r"if \(\$request_method !~ \^\(GET\|HEAD\)\$\)"
                self.assertGreaterEqual(
                    len(re.findall(method_rule, rendered)),
                    3,
                    "every API location must reject methods other than GET and HEAD",
                )
                self.assertGreaterEqual(rendered.count("return 405;"), 3)

    def test_compose_allows_put_only_for_holdings(self):
        """Portfolio, watchlist, and dividend saves are the one browser write."""
        compose = _render_with_dummy_key(_read(TEMPLATE))
        self.assertIn("location ^~ /api/holdings/", compose)
        self.assertIn("if ($request_method !~ ^(GET|HEAD|PUT)$)", compose)
        self.assertIn("proxy_pass http://$oobir_upstream:2009$request_uri;", compose)
        holdings = re.search(
            r"location \^~ /api/holdings/ \{(.*?)(?=\n    location )",
            compose,
            re.DOTALL,
        )
        self.assertIsNotNone(holdings, "holdings location is missing")
        self.assertIn(f"proxy_set_header X-API-Key {DUMMY_KEY};", holdings.group(1))
        self.assertIn("limit_req zone=oobir_api burst=10 nodelay;", holdings.group(1))

        kubernetes = self._templates()["kubernetes"]
        self.assertNotIn("location ^~ /api/holdings/", kubernetes)
        self.assertNotIn("/api/holdings/", kubernetes)

    def test_templates_carry_general_and_heavy_rate_limits(self):
        for name, template in self._templates().items():
            with self.subTest(source=name):
                rendered = _render_with_dummy_key(template)
                self.assertIn("limit_req zone=oobir_api burst=10 nodelay;", rendered)
                self.assertIn("limit_req zone=oobir_heavy burst=3 nodelay;", rendered)
                self.assertIn(
                    "location ~ ^/api/(ml/|predict/|price-history/|"
                    "option-chain/|export/price-history/)",
                    rendered,
                )

    def test_docs_routes_do_not_get_the_key(self):
        for name, template in self._templates().items():
            with self.subTest(source=name):
                rendered = _render_with_dummy_key(template)
                for route in ("/docs", "/openapi.json", "/redoc"):
                    match = re.search(
                        r"location\s+" + re.escape(route) + r"\s*\{(.*?)\n\s*\}",
                        rendered,
                        re.DOTALL,
                    )
                    self.assertIsNotNone(match, f"{route} location is missing")
                    self.assertNotIn("X-API-Key", match.group(1))


class TestRateLimitConfig(unittest.TestCase):
    """Rate limits key on the real client IP and use HTTP 429."""

    def _rate_configs(self):
        k8s_text = _read(K8S_WEB)
        k8s_rate = _extract_configmap_entry(k8s_text, "00-ratelimit.conf")
        self.assertIsNotNone(k8s_rate, "Kubernetes rate config is missing")
        return {"compose": _read(RATE_LIMIT), "kubernetes": k8s_rate}

    def test_real_ip_and_zone_values(self):
        expected_fragments = [
            "set_real_ip_from 10.0.0.0/8;",
            "set_real_ip_from 172.16.0.0/12;",
            "set_real_ip_from 192.168.0.0/16;",
            "real_ip_header X-Forwarded-For;",
            "real_ip_recursive on;",
            "limit_req_zone $binary_remote_addr zone=oobir_api:10m rate=5r/s;",
            "limit_req_zone $binary_remote_addr zone=oobir_heavy:10m rate=1r/s;",
            "limit_req_status 429;",
        ]
        for name, contents in self._rate_configs().items():
            with self.subTest(source=name):
                for fragment in expected_fragments:
                    self.assertIn(fragment, contents)


class TestEntrypointKeyDerivation(unittest.TestCase):
    """The sourced entrypoint uses the first key and never prints it."""

    def test_first_comma_separated_key_is_trimmed(self):
        env = dict(os.environ)
        env["OOBIR_API_KEYS"] = " first-key , second-key "
        env.pop("OOBIR_API_KEY", None)
        result = subprocess.run(
            [
                "sh",
                "-c",
                f'. "{ENTRYPOINT}"; printf "%s" "$OOBIR_API_KEY"',
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "first-key")
        self.assertNotIn("first-key", result.stderr)

    def test_missing_key_list_exports_an_empty_value(self):
        env = dict(os.environ)
        env.pop("OOBIR_API_KEYS", None)
        env.pop("OOBIR_API_KEY", None)
        result = subprocess.run(
            [
                "sh",
                "-c",
                f'. "{ENTRYPOINT}"; printf "%s" "$OOBIR_API_KEY"',
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")


class TestKubernetesAndComposeWiring(unittest.TestCase):
    """Manifests mount templates and read the key from the existing secret."""

    def test_kubernetes_uses_secret_template_and_filter(self):
        text = _read(K8S_WEB)
        self.assertIn("default.conf.template: |", text)
        self.assertIn("00-ratelimit.conf: |", text)
        self.assertIn("05-derive-proxy-key.envsh: |", text)
        self.assertIn("key: OOBIR_API_KEYS", text)
        self.assertIn("NGINX_ENVSUBST_FILTER", text)
        self.assertIn('value: "^OOBIR_API_KEY$"', text)
        self.assertIn("/etc/nginx/templates/default.conf.template", text)
        self.assertIn("/etc/nginx/conf.d/00-ratelimit.conf", text)
        self.assertIn("/docker-entrypoint.d/05-derive-proxy-key.envsh", text)
        self.assertNotIn("mountPath: /etc/nginx/conf.d/default.conf", text)

    def test_compose_uses_secret_template_and_filter(self):
        text = _read(COMPOSE)
        self.assertIn(
            "./web/nginx.conf:/etc/nginx/templates/default.conf.template:ro",
            text,
        )
        self.assertIn(
            "./web/00-ratelimit.conf:/etc/nginx/conf.d/00-ratelimit.conf:ro",
            text,
        )
        self.assertIn(
            "./web/05-derive-proxy-key.envsh:"
            "/docker-entrypoint.d/05-derive-proxy-key.envsh:ro",
            text,
        )
        self.assertIn(
            "OOBIR_API_KEYS=${OOBIR_API_KEYS:?OOBIR_API_KEYS must be set}",
            text,
        )
        self.assertIn("NGINX_ENVSUBST_FILTER=^OOBIR_API_KEY$", text)


class TestComposeUpstreamWiring(unittest.TestCase):
    """The nginx upstream is a Compose service, not an unassigned address."""

    def test_proxy_targets_are_services_defined_by_compose(self):
        services = _compose_services(_read(COMPOSE))
        self.assertIn("app", services)

        template = _read(TEMPLATE)
        upstream_vars = dict(UPSTREAM_VAR.findall(template))
        matches = PROXY_TARGET.findall(template)
        self.assertTrue(matches, "the template should proxy at least one route")

        for host, port in matches:
            with self.subTest(host=host, port=port):
                if host.startswith("$"):
                    self.assertIn(
                        host,
                        upstream_vars,
                        f"{host} has no set directive",
                    )
                    host = upstream_vars[host]
                self.assertFalse(
                    IPV4.match(host),
                    f"{host} is a fixed address, not a Compose service name",
                )
                self.assertIn(host, services)
                self.assertEqual(port, "2009")

    def test_compose_template_resolves_app_at_request_time(self):
        template = _read(TEMPLATE)
        self.assertIn("resolver 127.0.0.11 valid=10s ipv6=off;", template)
        self.assertIn("set $oobir_upstream app;", template)
        self.assertNotRegex(template, r"proxy_pass\s+http://app:2009")
        rendered = _render_with_dummy_key(template)
        self.assertIn("set $oobir_upstream app;", rendered)
        self.assertIn("proxy_pass http://$oobir_upstream:2009", rendered)

    def test_compose_app_publishes_the_proxied_container_port(self):
        text = _read(COMPOSE)
        self.assertIn('"2010:2009"', text)
        self.assertIn("proxy_pass http://$oobir_upstream:2009", _read(TEMPLATE))


class TestWebAssetsDoNotCarryTheProxyKey(unittest.TestCase):
    """The key and the template variable stay out of HTML and JS."""

    def test_assets_have_no_proxy_key_or_template_variable(self):
        for path in WEB_DIR.iterdir():
            if path.suffix not in {".html", ".js", ".css", ".svg"}:
                continue
            text = _read(path)
            with self.subTest(file=path.name):
                self.assertNotIn(DUMMY_KEY, text)
                self.assertNotIn("${OOBIR_API_KEY}", text)
                for match in re.finditer(
                    r"['\"]X-API-Key['\"]\s*:\s*['\"]([^'\"]+)['\"]", text
                ):
                    self.assertEqual(
                        match.group(1),
                        LEGACY_TEST_KEY,
                        "only the existing hardcoded test key is allowed",
                    )


if __name__ == "__main__":
    unittest.main()

"""Unit tests for configurable CORS origins in flow_api."""

import os
import unittest

from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

import flow_api
from fastapi_app import build_fastapi


def _cors_test_app(origins, allow_credentials):
    """Build a minimal app using the resolved CORS settings."""
    test_app = build_fastapi()
    test_app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=allow_credentials,
        allow_methods=["GET"],
        allow_headers=["*"],
    )

    @test_app.get("/ping")
    def ping():
        return {"ok": True}

    return test_app


class TestCORSOriginsFromEnv(unittest.TestCase):
    """Verify parsing of OOBIR_CORS_ORIGINS."""

    def test_default_origins_when_unset_or_empty(self):
        for raw in (None, "", "   ", " , ", ",,"):
            with self.subTest(raw=raw):
                origins, credentials = flow_api.cors_origins_from_env(raw)
                self.assertEqual(origins, flow_api.DEFAULT_ALLOWED_ORIGINS)
                self.assertTrue(credentials)

    def test_whitespace_only_or_empty_comma_segments_are_ignored(self):
        origins, credentials = flow_api.cors_origins_from_env("   , , \t , \n ")
        self.assertEqual(origins, flow_api.DEFAULT_ALLOWED_ORIGINS)
        self.assertTrue(credentials)

    def test_custom_origins_trim_whitespace_and_drop_empty_entries(self):
        origins, credentials = flow_api.cors_origins_from_env(
            " https://app.example.com , ,https://admin.example.com  "
        )
        self.assertEqual(
            origins, ["https://app.example.com", "https://admin.example.com"]
        )
        self.assertTrue(credentials)

    def test_wildcard_disables_credentials(self):
        origins, credentials = flow_api.cors_origins_from_env(" * ")
        self.assertEqual(origins, ["*"])
        self.assertFalse(credentials)

    def test_wildcard_among_other_origins_disables_credentials(self):
        origins, credentials = flow_api.cors_origins_from_env(
            "https://app.example.com, *"
        )
        self.assertEqual(origins, ["https://app.example.com", "*"])
        self.assertFalse(credentials)

    def test_duplicate_origins_are_preserved_without_deduplication(self):
        origins, credentials = flow_api.cors_origins_from_env(
            "https://app.example.com, https://app.example.com,https://app.example.com"
        )
        self.assertEqual(origins, ["https://app.example.com"] * 3)
        self.assertTrue(credentials)

    def test_duplicate_wildcard_entries_still_disable_credentials(self):
        origins, credentials = flow_api.cors_origins_from_env("*, * ,*")
        self.assertEqual(origins, ["*", "*", "*"])
        self.assertFalse(credentials)

    def test_trailing_slash_and_plain_entries_stay_distinct(self):
        origins, credentials = flow_api.cors_origins_from_env(
            "https://app.example.com/ , https://app.example.com"
        )
        self.assertEqual(
            origins, ["https://app.example.com/", "https://app.example.com"]
        )
        self.assertTrue(credentials)

    def test_origin_case_is_preserved_without_normalization(self):
        origins, credentials = flow_api.cors_origins_from_env(
            "https://APP.example.com, HTTPS://Admin.Example.com"
        )
        self.assertEqual(
            origins, ["https://APP.example.com", "HTTPS://Admin.Example.com"]
        )
        self.assertTrue(credentials)

    def test_unexpected_schemes_are_passed_through_without_validation(self):
        origins, credentials = flow_api.cors_origins_from_env(
            "ftp://files.example.com, javascript:alert(1), app.example.com:8443"
        )
        self.assertEqual(
            origins,
            [
                "ftp://files.example.com",
                "javascript:alert(1)",
                "app.example.com:8443",
            ],
        )
        self.assertTrue(credentials)

    def test_wildcard_pattern_entries_do_not_disable_credentials(self):
        origins, credentials = flow_api.cors_origins_from_env(
            "https://*.example.com, https://app.example.com/*"
        )
        self.assertEqual(
            origins, ["https://*.example.com", "https://app.example.com/*"]
        )
        self.assertTrue(credentials)

    @unittest.skipIf(
        bool(os.getenv("OOBIR_CORS_ORIGINS")), "API imported with custom origins"
    )
    def test_app_uses_default_cors_settings(self):
        cors = next(
            middleware
            for middleware in flow_api.app.user_middleware
            if middleware.cls is CORSMiddleware
        )
        self.assertEqual(cors.kwargs["allow_origins"], flow_api.DEFAULT_ALLOWED_ORIGINS)
        self.assertTrue(cors.kwargs["allow_credentials"])


class TestCORSHeaders(unittest.TestCase):
    """Verify resolved settings produce the expected CORS response headers."""

    def test_custom_origin_is_allowed_with_credentials(self):
        origins, credentials = flow_api.cors_origins_from_env(
            "https://app.example.com, "
        )
        with TestClient(_cors_test_app(origins, credentials)) as client:
            response = client.get(
                "/ping", headers={"Origin": "https://app.example.com"}
            )
        self.assertEqual(
            response.headers["access-control-allow-origin"], "https://app.example.com"
        )
        self.assertEqual(response.headers["access-control-allow-credentials"], "true")

    def test_wildcard_origin_is_allowed_without_credentials(self):
        origins, credentials = flow_api.cors_origins_from_env("*")
        with TestClient(_cors_test_app(origins, credentials)) as client:
            response = client.get("/ping", headers={"Origin": "https://other.example"})
        self.assertEqual(response.headers["access-control-allow-origin"], "*")
        self.assertNotIn("access-control-allow-credentials", response.headers)

    def test_origin_with_different_case_is_not_allowed(self):
        origins, credentials = flow_api.cors_origins_from_env("https://app.example.com")
        with TestClient(_cors_test_app(origins, credentials)) as client:
            response = client.get(
                "/ping", headers={"Origin": "https://APP.example.com"}
            )
        self.assertNotIn("access-control-allow-origin", response.headers)

    def test_origin_with_trailing_slash_is_not_allowed(self):
        origins, credentials = flow_api.cors_origins_from_env("https://app.example.com")
        with TestClient(_cors_test_app(origins, credentials)) as client:
            response = client.get(
                "/ping", headers={"Origin": "https://app.example.com/"}
            )
        self.assertNotIn("access-control-allow-origin", response.headers)

    def test_duplicate_configured_origins_still_match_requests(self):
        origins, credentials = flow_api.cors_origins_from_env(
            "https://app.example.com, https://app.example.com"
        )
        with TestClient(_cors_test_app(origins, credentials)) as client:
            response = client.get(
                "/ping", headers={"Origin": "https://app.example.com"}
            )
        self.assertEqual(
            response.headers["access-control-allow-origin"], "https://app.example.com"
        )

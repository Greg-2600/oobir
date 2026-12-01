"""Offline tests for the pluggable price-history provider interface."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import market_data_fallback


def _provider(name, fetch):
    return market_data_fallback.PriceHistoryProvider(name, fetch)


ROWS = [{"Date": "2024-01-02", "Close": 10.5, "Volume": 1000.0}]


class TestProviderRegistry(unittest.TestCase):
    def setUp(self):
        self._cleanup_names = []

    def tearDown(self):
        for name in self._cleanup_names:
            market_data_fallback.unregister_price_history_provider(name)

    def _register(self, provider, **kwargs):
        self._cleanup_names.append(provider.name)
        return market_data_fallback.register_price_history_provider(provider, **kwargs)

    def test_stooq_is_registered_by_default(self):
        self.assertIn(
            market_data_fallback.STOOQ_PROVIDER_NAME,
            market_data_fallback.available_price_history_providers(),
        )

    def test_register_appends_and_prepend_reorders(self):
        appended = self._register(_provider("appended", lambda _s, _m: None))
        self.assertEqual(
            market_data_fallback.available_price_history_providers()[-1],
            appended.name,
        )

        prepended = _provider("first", lambda _s, _m: None)
        self._register(prepended, prepend=True)
        self.assertEqual(
            market_data_fallback.available_price_history_providers()[0],
            "first",
        )

    def test_duplicate_registration_requires_replace(self):
        provider = _provider("duplicate", lambda _s, _m: None)
        self._register(provider)

        with self.assertRaises(ValueError):
            market_data_fallback.register_price_history_provider(provider)

        replacement = _provider("duplicate", lambda _s, _m: ROWS)
        self._register(replacement, replace=True)
        self.assertEqual(
            market_data_fallback.available_price_history_providers().count("duplicate"),
            1,
        )

    def test_unregister_reports_whether_provider_existed(self):
        provider = _provider("removable", lambda _s, _m: None)
        self._register(provider)

        self.assertTrue(
            market_data_fallback.unregister_price_history_provider("removable")
        )
        self.assertFalse(
            market_data_fallback.unregister_price_history_provider("removable")
        )
        self.assertNotIn(
            "removable",
            market_data_fallback.available_price_history_providers(),
        )

    def test_invalid_provider_is_rejected(self):
        with self.assertRaises(TypeError):
            market_data_fallback.register_price_history_provider("not-a-provider")

        with self.assertRaises(ValueError):
            market_data_fallback.register_price_history_provider(
                _provider("", lambda _s, _m: None)
            )

        with self.assertRaises(TypeError):
            market_data_fallback.register_price_history_provider(
                _provider("not-callable", None)
            )


class TestProviderChain(unittest.TestCase):
    def test_first_provider_with_rows_wins_and_trims(self):
        calls = []

        def first(symbol, max_rows):
            calls.append(("first", symbol, max_rows))
            return []

        def second(symbol, max_rows):
            calls.append(("second", symbol, max_rows))
            return ROWS + [{"Date": "2024-01-03", "Close": 11.0}]

        rows = market_data_fallback.fetch_price_history(
            "AAPL",
            max_rows=1,
            providers=[
                _provider("first", first),
                _provider("second", second),
                _provider("unused", lambda _s, _m: self.fail("should not run")),
            ],
        )

        self.assertEqual(rows, [{"Date": "2024-01-03", "Close": 11.0}])
        self.assertEqual(
            calls,
            [("first", "AAPL", 1), ("second", "AAPL", 1)],
        )

    def test_provider_exception_is_logged_and_next_provider_runs(self):
        def broken(_symbol, _max_rows):
            raise RuntimeError("provider down")

        with self.assertLogs(market_data_fallback.logger, level="WARNING") as logs:
            rows = market_data_fallback.fetch_price_history(
                "AAPL",
                providers=[
                    _provider("broken", broken),
                    _provider("healthy", lambda _s, _m: ROWS),
                ],
            )

        self.assertEqual(rows, ROWS)
        self.assertIn("broken", "\n".join(logs.output))

    def test_non_positive_max_rows_keeps_all_rows(self):
        rows = market_data_fallback.fetch_price_history(
            "AAPL",
            max_rows=0,
            providers=[_provider("all", lambda _s, _m: ROWS + ROWS)],
        )
        self.assertEqual(len(rows), 2)

    def test_registered_provider_is_used_before_stooq_when_prepended(self):
        calls = []

        def fake(symbol, max_rows):
            calls.append((symbol, max_rows))
            return ROWS

        provider = _provider("fake", fake)
        market_data_fallback.register_price_history_provider(provider, prepend=True)
        self.addCleanup(market_data_fallback.unregister_price_history_provider, "fake")

        rows = market_data_fallback.fetch_price_history("AAPL", max_rows=5)

        self.assertEqual(rows, ROWS)
        self.assertEqual(calls, [("AAPL", 5)])

    def test_empty_chain_returns_none(self):
        self.assertIsNone(
            market_data_fallback.fetch_price_history("AAPL", providers=[])
        )


if __name__ == "__main__":
    unittest.main()

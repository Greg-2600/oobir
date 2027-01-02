"""Offline edge-case tests for market_data_fallback.

Covers registry ordering (append, prepend, replace), provider entries with
missing or invalid fields, empty and non-list payloads, non-finite numeric
values, and Stooq CSV edge cases such as absent or extra columns and blank
lines.
"""

import logging
import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import market_data_fallback

ROWS = [{"Date": "2024-01-02", "Close": 10.5, "Volume": 1000.0}]


def _provider(name, fetch):
    return market_data_fallback.PriceHistoryProvider(name, fetch)


def _three_rows():
    return [
        {"Date": "2024-01-02", "Close": 10.5},
        {"Date": "2024-01-03", "Close": 11.0},
        {"Date": "2024-01-04", "Close": 11.5},
    ]


@pytest.fixture(autouse=True)
def isolated_provider_registry(monkeypatch):
    """Run against a copy of the registry so global provider state is kept."""
    monkeypatch.setattr(
        market_data_fallback, "_PROVIDERS", list(market_data_fallback._PROVIDERS)
    )


class TestProviderRegistryOrdering:
    """Registration order defines the fallback chain order."""

    def test_registration_order_matches_fallback_order(self):
        market_data_fallback.register_price_history_provider(
            _provider("alpha", lambda _s, _m: ROWS)
        )
        market_data_fallback.register_price_history_provider(
            _provider("beta", lambda _s, _m: ROWS)
        )
        assert market_data_fallback.available_price_history_providers() == (
            "stooq",
            "alpha",
            "beta",
        )

        market_data_fallback.register_price_history_provider(
            _provider("gamma", lambda _s, _m: ROWS), prepend=True
        )
        assert market_data_fallback.available_price_history_providers() == (
            "gamma",
            "stooq",
            "alpha",
            "beta",
        )

    def test_duplicate_registration_raises_and_keeps_original(self):
        def original_fetch(_symbol, _max_rows):
            return ROWS

        market_data_fallback.register_price_history_provider(
            _provider("alpha", original_fetch)
        )

        with pytest.raises(ValueError, match="already registered"):
            market_data_fallback.register_price_history_provider(
                _provider("alpha", lambda _s, _m: None)
            )

        registered = market_data_fallback._PROVIDERS
        alpha = next(p for p in registered if p.name == "alpha")
        assert alpha.fetch is original_fetch
        assert market_data_fallback.available_price_history_providers() == (
            "stooq",
            "alpha",
        )

    def test_replace_registration_moves_the_provider_to_the_end(self):
        market_data_fallback.register_price_history_provider(
            _provider("alpha", lambda _s, _m: ROWS)
        )
        market_data_fallback.register_price_history_provider(
            _provider("beta", lambda _s, _m: ROWS)
        )

        def replacement_fetch(_symbol, _max_rows):
            return ROWS

        market_data_fallback.register_price_history_provider(
            _provider("alpha", replacement_fetch),
            replace=True,
        )

        assert market_data_fallback.available_price_history_providers() == (
            "stooq",
            "beta",
            "alpha",
        )
        alpha = next(p for p in market_data_fallback._PROVIDERS if p.name == "alpha")
        assert alpha.fetch is replacement_fetch

    def test_replace_with_prepend_puts_the_provider_first(self):
        market_data_fallback.register_price_history_provider(
            _provider("alpha", lambda _s, _m: ROWS)
        )
        market_data_fallback.register_price_history_provider(
            _provider("alpha", lambda _s, _m: ROWS),
            replace=True,
            prepend=True,
        )
        assert market_data_fallback.available_price_history_providers() == (
            "alpha",
            "stooq",
        )

    def test_provider_with_whitespace_name_is_rejected(self):
        with pytest.raises(ValueError, match="name must not be empty"):
            market_data_fallback.register_price_history_provider(
                _provider("   ", lambda _s, _m: ROWS)
            )


class TestExplicitProviderChain:
    """Explicit chains skip broken entries and honor max_rows."""

    def test_primary_provider_success_short_circuits_fallback(self):
        primary = MagicMock(return_value=ROWS)
        fallback = MagicMock(return_value=_three_rows())

        rows = market_data_fallback.fetch_price_history(
            "AAPL",
            max_rows=2,
            providers=[_provider("primary", primary), _provider("fallback", fallback)],
        )

        assert rows == ROWS[-2:]
        primary.assert_called_once_with("AAPL", 2)
        fallback.assert_not_called()

    @pytest.mark.parametrize(
        "primary_result",
        [None, [], RuntimeError("primary unavailable")],
        ids=["none", "empty", "raises"],
    )
    def test_primary_miss_or_error_uses_fallback(self, primary_result):
        primary = MagicMock()
        if isinstance(primary_result, Exception):
            primary.side_effect = primary_result
        else:
            primary.return_value = primary_result
        fallback = MagicMock(return_value=ROWS)

        rows = market_data_fallback.fetch_price_history(
            "AAPL",
            providers=[_provider("primary", primary), _provider("fallback", fallback)],
        )

        assert rows == ROWS
        primary.assert_called_once_with("AAPL", 121)
        fallback.assert_called_once_with("AAPL", 121)

    @pytest.mark.parametrize(
        "primary_result",
        ["not rows", [{"Date": "", "Close": 10.5}]],
        ids=["non-list", "invalid-row"],
    )
    def test_malformed_primary_payload_uses_fallback(self, primary_result):
        primary = MagicMock(return_value=primary_result)
        fallback = MagicMock(return_value=ROWS)

        rows = market_data_fallback.fetch_price_history(
            "AAPL",
            providers=[_provider("primary", primary), _provider("fallback", fallback)],
        )

        assert rows == ROWS
        primary.assert_called_once()
        fallback.assert_called_once()

    def test_all_providers_failing_or_empty_returns_none_in_order(self):
        calls = []

        def fails(symbol, max_rows):
            calls.append(("raises", symbol, max_rows))
            raise RuntimeError("offline")

        def empty(symbol, max_rows):
            calls.append(("empty", symbol, max_rows))
            return []

        def malformed(symbol, max_rows):
            calls.append(("malformed", symbol, max_rows))
            return {"Date": "2024-01-02", "Close": 10.5}

        rows = market_data_fallback.fetch_price_history(
            "AAPL",
            max_rows=7,
            providers=[
                _provider("raises", fails),
                _provider("empty", empty),
                _provider("malformed", malformed),
            ],
        )

        assert rows is None
        assert calls == [
            ("raises", "AAPL", 7),
            ("empty", "AAPL", 7),
            ("malformed", "AAPL", 7),
        ]

    def test_provider_without_fetch_attribute_is_skipped(self, caplog):
        with caplog.at_level(logging.WARNING, logger="market_data_fallback"):
            rows = market_data_fallback.fetch_price_history(
                "AAPL",
                providers=[
                    SimpleNamespace(name="no-fetch"),
                    _provider("healthy", lambda _s, _m: ROWS),
                ],
            )

        assert rows == ROWS
        assert "invalid" in caplog.text

    def test_provider_with_missing_name_logs_unknown(self, caplog):
        def broken(_symbol, _max_rows):
            raise RuntimeError("boom")

        with caplog.at_level(logging.WARNING, logger="market_data_fallback"):
            rows = market_data_fallback.fetch_price_history(
                "AAPL",
                providers=[SimpleNamespace(fetch=broken)],
            )

        assert rows is None
        assert "unknown" in caplog.text
        assert "RuntimeError" in caplog.text

    @pytest.mark.parametrize("max_rows", [0, -1])
    def test_max_rows_zero_or_negative_keeps_every_row(self, max_rows):
        payload = _three_rows()

        rows = market_data_fallback.fetch_price_history(
            "AAPL",
            max_rows=max_rows,
            providers=[_provider("p", lambda _s, _m: payload)],
        )

        assert rows == payload


class TestValidPriceRows:
    """Row validation rejects empty, non-finite, and blank values."""

    @pytest.mark.parametrize(
        "payload", [None, [], "rows", {"Date": "2024-01-02", "Close": 10.5}]
    )
    def test_non_list_or_empty_payloads_are_invalid(self, payload):
        assert market_data_fallback._valid_price_rows(payload) is False

    @pytest.mark.parametrize(
        "close", ["nan", "inf", "-inf", float("nan"), float("inf")]
    )
    def test_non_finite_closes_are_invalid(self, close):
        row = {"Date": "2024-01-02", "Close": close}
        assert market_data_fallback._valid_price_rows([row]) is False

    @pytest.mark.parametrize("date", [None, "", "   "])
    def test_blank_or_missing_dates_are_invalid(self, date):
        row = {"Date": date, "Close": 10.5}
        assert market_data_fallback._valid_price_rows([row]) is False

    def test_one_invalid_row_rejects_the_whole_payload(self):
        payload = [
            {"Date": "2024-01-02", "Close": 10.5},
            {"Date": "2024-01-03", "Close": "N/A"},
        ]
        assert market_data_fallback._valid_price_rows(payload) is False

    def test_valid_rows_pass(self):
        assert market_data_fallback._valid_price_rows(ROWS) is True


class TestNumberParsing:
    """CSV cells convert to floats or collapse to None."""

    @pytest.mark.parametrize("value", [None, "", "   ", "N/A", "10.5.5"])
    def test_missing_and_unparseable_values_are_none(self, value):
        assert market_data_fallback._number(value) is None

    @pytest.mark.parametrize(
        ("value", "expected"), [(" 10.5 ", 10.5), ("1e3", 1000.0), (42, 42.0)]
    )
    def test_parseable_values_convert_to_float(self, value, expected):
        assert market_data_fallback._number(value) == expected


class TestStooqCsvEdgeCases:
    """Parser handles absent columns, blank lines, and extra columns."""

    @pytest.mark.parametrize(
        "csv_text",
        [
            "Open,High,Low,Close,Volume\n10,11,9,10.5,1000\n",
            "Date,Open,High,Low,Volume\n2024-01-02,10,11,9,1000\n",
        ],
    )
    def test_csv_missing_a_required_column_has_no_rows(self, csv_text):
        assert market_data_fallback._parse_stooq_csv(csv_text) == []

    def test_minimal_csv_fills_missing_columns_with_none(self):
        rows = market_data_fallback._parse_stooq_csv("Date,Close\n2024-01-02,10.5\n")

        assert rows == [
            {
                "Date": "2024-01-02",
                "Open": None,
                "High": None,
                "Low": None,
                "Close": 10.5,
                "Volume": None,
                "Dividends": 0.0,
                "Stock Splits": 0.0,
            }
        ]

    def test_blank_lines_are_tolerated(self):
        rows = market_data_fallback._parse_stooq_csv(
            "Date,Close\n\n2024-01-02,10.5\n\n"
        )
        assert len(rows) == 1
        assert rows[0]["Close"] == 10.5

    def test_surrounding_whitespace_in_cells_is_stripped_for_numbers(self):
        rows = market_data_fallback._parse_stooq_csv("Date,Close\n2024-01-02, 10.5 \n")
        assert len(rows) == 1
        assert rows[0]["Close"] == 10.5

    def test_extra_columns_do_not_change_the_row_shape(self):
        rows = market_data_fallback._parse_stooq_csv(
            "Date,Close,Extra\n2024-01-02,10.5,ignored\n"
        )

        assert len(rows) == 1
        assert set(rows[0]) == {
            "Date",
            "Open",
            "High",
            "Low",
            "Close",
            "Volume",
            "Dividends",
            "Stock Splits",
        }

    @patch("market_data_fallback.requests.get")
    def test_non_finite_close_values_are_treated_as_a_miss(self, mock_get):
        csv_text = "Date,Close\n2024-01-02,nan\n2024-01-03,inf\n"

        parsed = market_data_fallback._parse_stooq_csv(csv_text)
        assert [row["Date"] for row in parsed] == ["2024-01-02", "2024-01-03"]

        mock_get.return_value = MagicMock(text=csv_text)
        assert market_data_fallback.fetch_price_history("AAPL") is None

    @patch("market_data_fallback.requests.get")
    def test_empty_or_whitespace_symbols_short_circuit(self, mock_get):
        for symbol in ("", "   "):
            assert market_data_fallback.fetch_price_history(symbol) is None
        mock_get.assert_not_called()

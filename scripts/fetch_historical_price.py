#!/usr/bin/env python3
"""Fetch full historical price data for a ticker and save as JSON.

Usage:
    python scripts/fetch_historical_price.py AAPL
    python scripts/fetch_historical_price.py AAPL MSFT GOOG
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import yfinance as yf

# Tickers become part of the output filename, so reject anything that could
# contain a path separator or escape the historical_data directory.
_SYMBOL_RE = re.compile(r"^[A-Z0-9^][A-Z0-9.\-=^]{0,14}$")
INVALID_TICKER = "invalid ticker symbol"


def fetch_history(ticker: str) -> dict:
    """Return full historical price data in pandas 'table' JSON format."""
    yf_obj = yf.Ticker(ticker)
    history = yf_obj.history(period="max")
    if history is None or history.empty:
        raise ValueError(f"No historical data returned for ticker '{ticker}'")
    return json.loads(history.to_json(orient="table"))


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fetch full historical price data and save to historical_data folder."
    )
    parser.add_argument(
        "tickers", nargs="+", help="Ticker symbols (e.g., AAPL BTC-USD)"
    )
    args = parser.parse_args()

    output_dir = Path(__file__).resolve().parent.parent / "historical_data"
    output_dir.mkdir(parents=True, exist_ok=True)
    successes = 0
    errors = 0

    for raw in args.tickers:
        ticker = raw.strip().upper()
        if not ticker:
            continue
        if not _SYMBOL_RE.fullmatch(ticker):
            print(f"Error fetching {ticker}: {INVALID_TICKER}")
            errors += 1
            continue
        try:
            output_path = output_dir / f"{ticker}_price_history_all.json"
            payload = fetch_history(ticker)
            output_path.write_text(json.dumps(payload, indent=2))
            print(
                f"Saved {ticker} history ({len(payload.get('data', []))} rows) to {output_path}"
            )
            successes += 1
        except Exception as exc:
            print(f"Error fetching {ticker}: {exc}")
            errors += 1

    print(f"History fetch summary: {successes} success, {errors} errors")
    if successes == 0:
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

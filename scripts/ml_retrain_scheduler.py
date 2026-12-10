#!/usr/bin/env python3
"""Weekday scheduler that retrains and re-registers the persisted ML model.

Uses only the standard library, mirroring ``scripts/daily_sync_scheduler.py``.
Training runs against stored history only, so scheduling never calls yfinance.

Environment variables:
    ML_RETRAIN_HOUR   — Hour (0-23) to retrain (default: 19 = 7 PM local time)
    ML_RETRAIN_MINUTE — Minute (0-59) to retrain (default: 0)
    ML_RETRAIN_ON_STARTUP — If "1", retrain immediately (default: 0)
    TZ                — Timezone used for scheduling (default: system local time)

Usage:
    python scripts/ml_retrain_scheduler.py            # long-running scheduler
    python scripts/ml_retrain_scheduler.py --once     # one run, e.g. from cron
"""

from __future__ import annotations

import argparse
import os
import subprocess  # nosec B404
import sys
import time
from datetime import datetime, timedelta

RETRAIN_HOUR = int(os.environ.get("ML_RETRAIN_HOUR", "19"))
RETRAIN_MINUTE = int(os.environ.get("ML_RETRAIN_MINUTE", "0"))
RETRAIN_ON_STARTUP = os.environ.get("ML_RETRAIN_ON_STARTUP", "0") == "1"
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_retrain() -> int:
    """Run the offline ML training CLI and return its exit code."""
    print(f"\n{'=' * 60}")
    print(f"Retraining ML model at {datetime.now()}")
    print(f"{'=' * 60}\n", flush=True)

    result = subprocess.run(  # nosec B603
        [sys.executable, "-m", "ml", "train"],
        cwd=PROJECT_ROOT,
        check=False,
    )

    print(f"\nRetraining finished with exit code {result.returncode}", flush=True)
    return result.returncode


def next_run_time() -> datetime:
    """Calculate the next weekday retraining time."""
    now = datetime.now()
    target = now.replace(
        hour=RETRAIN_HOUR, minute=RETRAIN_MINUTE, second=0, microsecond=0
    )
    if target <= now:
        target += timedelta(days=1)
    while target.weekday() in (5, 6):
        target += timedelta(days=1)
    return target


def main(argv=None) -> int:
    """Run one retraining cycle or loop forever on the configured schedule."""
    parser = argparse.ArgumentParser(description="Retrain the persisted ML model")
    parser.add_argument(
        "--once", action="store_true", help="retrain once and exit (for cron)"
    )
    args = parser.parse_args(argv)

    if args.once:
        return run_retrain()

    print(f"oobir ML retrain scheduler started at {datetime.now()}")
    print(
        f"Schedule: weekdays at {RETRAIN_HOUR:02d}:{RETRAIN_MINUTE:02d} "
        f"(TZ={os.environ.get('TZ', 'system default')})"
    )
    print(f"Retrain on startup: {RETRAIN_ON_STARTUP}", flush=True)

    if RETRAIN_ON_STARTUP:
        run_retrain()

    while True:
        target = next_run_time()
        wait_seconds = (target - datetime.now()).total_seconds()
        print(
            f"Next retrain scheduled for {target} ({wait_seconds / 3600:.1f}h from now)",
            flush=True,
        )

        while True:
            remaining = (target - datetime.now()).total_seconds()
            if remaining <= 0:
                break
            time.sleep(min(remaining, 60))

        run_retrain()


if __name__ == "__main__":
    raise SystemExit(main())

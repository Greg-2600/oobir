"""Integration tests for the PostgreSQL/TimescaleDB data layer.

The suite starts a throwaway PostgreSQL server in a temporary directory when
the server binaries (``initdb``, ``pg_ctl`` and ``postgres``) are available.
It skips cleanly when no server is installed, so the normal offline unit suite
still works on machines without PostgreSQL. Point ``OOBIR_TEST_PG_BINDIR`` at a
non-standard ``bin`` directory to use a specific installation.

When the TimescaleDB extension is installed and preloaded, the tests also run
the real ``db/init`` schema including the hypertable. Otherwise they run the
same schema with the Timescale-only statements removed, so the SQL used by
``db_timescale.py`` and ``scripts/daily_sync.py`` is still exercised against a
real PostgreSQL server. No network access is required.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import psycopg2
import pytest
from psycopg2.extras import Json, execute_values

import db_timescale
from scripts import daily_sync as sync

REPO_ROOT = Path(__file__).resolve().parent.parent
INIT_DIR = REPO_ROOT / "db" / "init"
PG_BINARIES = ("initdb", "pg_ctl", "postgres")


def _candidate_bindirs():
    override = os.environ.get("OOBIR_TEST_PG_BINDIR")
    if override:
        yield Path(override)
    for name in PG_BINARIES:
        found = shutil.which(name)
        if found:
            yield Path(found).parent
    for parent in (Path("/usr/lib/postgresql"), Path("/usr/local/pgsql")):
        if parent.is_dir():
            yield from sorted(parent.glob("*/bin"), reverse=True)


def _find_bindir():
    seen = set()
    for candidate in _candidate_bindirs():
        candidate = candidate.resolve()
        if candidate in seen:
            continue
        seen.add(candidate)
        if all((candidate / name).is_file() for name in PG_BINARIES):
            return candidate
    return None


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _run(command, **kwargs):
    return subprocess.run(command, check=True, text=True, capture_output=True, **kwargs)


def _stop_server(bindir, data_dir, env):
    if not (data_dir / "postmaster.pid").exists():
        return
    try:
        _run(
            [
                str(bindir / "pg_ctl"),
                "-D",
                str(data_dir),
                "-m",
                "immediate",
                "-w",
                "-t",
                "15",
                "stop",
            ],
            env=env,
        )
    except (OSError, subprocess.CalledProcessError):
        pass


@pytest.fixture(scope="session")
def pg_server():
    bindir = _find_bindir()
    if bindir is None:
        pytest.skip(
            "PostgreSQL server binaries are not installed; set "
            "OOBIR_TEST_PG_BINDIR to run the integration tests."
        )

    base = Path("/tmp") / f"oobir-pg-{os.getpid()}"
    shutil.rmtree(base, ignore_errors=True)
    data_dir = base / "data"
    socket_dir = base / "socket"
    socket_dir.mkdir(parents=True)
    log_file = base / "postgres.log"
    port = _free_port()

    env = os.environ.copy()
    env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"
    options = [
        "-p",
        str(port),
        "-k",
        str(socket_dir),
        "-c",
        "listen_addresses=",
    ]
    if (bindir.parent / "lib" / "timescaledb.so").is_file():
        options.extend(["-c", "shared_preload_libraries=timescaledb"])

    try:
        _run(
            [
                str(bindir / "initdb"),
                "-D",
                str(data_dir),
                "-A",
                "trust",
                "-U",
                "postgres",
                "--no-sync",
                "--locale=C",
                "--encoding=UTF8",
            ],
            env=env,
        )
        _run(
            [
                str(bindir / "pg_ctl"),
                "-D",
                str(data_dir),
                "-l",
                str(log_file),
                "-o",
                " ".join(options),
                "-w",
                "-t",
                "30",
                "start",
            ],
            env=env,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        _stop_server(bindir, data_dir, env)
        shutil.rmtree(base, ignore_errors=True)
        pytest.skip(f"Could not start a temporary PostgreSQL server: {exc}")

    try:
        yield {
            "bindir": bindir,
            "host": str(socket_dir),
            "port": port,
            "user": "postgres",
            "dbname": "oobir_test",
        }
    finally:
        _stop_server(bindir, data_dir, env)
        shutil.rmtree(base, ignore_errors=True)


def _shared_preload_libraries(conn):
    with conn.cursor() as cur:
        cur.execute("SHOW shared_preload_libraries")
        return {part.strip() for part in cur.fetchone()[0].split(",") if part.strip()}


def _timescaledb_available(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'timescaledb'")
        return cur.fetchone() is not None


def _strip_timescale(sql):
    lines = [
        line
        for line in sql.splitlines()
        if "timescaledb" not in line.lower() and "create_hypertable" not in line.lower()
    ]
    return "\n".join(lines)


def _execute_schema(conn, use_timescale):
    for path in sorted(INIT_DIR.glob("0[1-5]_*.sql")):
        sql = path.read_text(encoding="utf-8")
        if not use_timescale:
            sql = _strip_timescale(sql)
        with conn.cursor() as cur:
            cur.execute(sql)
    conn.commit()


@pytest.fixture(scope="session")
def pg_dsn(pg_server):
    admin_params = {
        "host": pg_server["host"],
        "port": pg_server["port"],
        "user": pg_server["user"],
        "dbname": "postgres",
    }
    admin = psycopg2.connect(**admin_params)
    admin.autocommit = True
    try:
        with admin.cursor() as cur:
            cur.execute("DROP DATABASE IF EXISTS oobir_test")
            cur.execute("CREATE DATABASE oobir_test")
    finally:
        admin.close()

    params = {
        "host": pg_server["host"],
        "port": pg_server["port"],
        "user": pg_server["user"],
        "dbname": "oobir_test",
    }
    conn = psycopg2.connect(**params)
    try:
        use_timescale = _timescaledb_available(conn) and (
            "timescaledb" in _shared_preload_libraries(conn)
        )
        try:
            _execute_schema(conn, use_timescale)
        except psycopg2.Error as exc:
            if use_timescale and "timescaledb" in str(exc).lower():
                conn.rollback()
                _execute_schema(conn, use_timescale=False)
            else:
                raise
    finally:
        conn.close()

    yield params


@pytest.fixture
def db(pg_dsn):
    conn = psycopg2.connect(**pg_dsn)
    with conn.cursor() as cur:
        cur.execute("SET TIME ZONE 'UTC'")
        cur.execute("TRUNCATE price_history, fundamentals, technical_indicators")
    conn.commit()
    try:
        yield conn
    finally:
        conn.close()


def test_schema_tables_exist(db):
    with db.cursor() as cur:
        cur.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public'"
        )
        tables = {row[0] for row in cur.fetchall()}

    assert {"price_history", "fundamentals", "technical_indicators"} <= tables


def test_timescaledb_hypertable_when_available(db):
    if not _timescaledb_available(db):
        pytest.skip("TimescaleDB extension is not available")
    if "timescaledb" not in _shared_preload_libraries(db):
        pytest.skip("TimescaleDB is not preloaded on this server")

    with db.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_extension WHERE extname = 'timescaledb'")
        if cur.fetchone() is None:
            pytest.skip("TimescaleDB extension is not installed in this database")
        cur.execute("SELECT hypertable_name FROM timescaledb_information.hypertables")
        hypertables = {row[0] for row in cur.fetchall()}

    assert "price_history" in hypertables


def test_price_history_roundtrip(db):
    rows = [
        (
            "AAPL",
            datetime(2024, 1, 2, tzinfo=UTC),
            100.0,
            105.0,
            99.0,
            103.0,
            1000,
            0.0,
            0.0,
        ),
        (
            "AAPL",
            datetime(2024, 1, 3, tzinfo=UTC),
            103.0,
            106.0,
            102.0,
            105.0,
            2000,
            0.0,
            0.0,
        ),
        (
            "MSFT",
            datetime(2024, 1, 3, tzinfo=UTC),
            200.0,
            205.0,
            199.0,
            203.0,
            3000,
            0.0,
            0.0,
        ),
    ]

    assert db_timescale.insert_price_history_rows(db, rows) == 3
    db.commit()

    start, end = db_timescale.get_ticker_date_range(db, "AAPL")
    assert start == datetime(2024, 1, 2, tzinfo=UTC)
    assert end == datetime(2024, 1, 3, tzinfo=UTC)

    history = db_timescale.fetch_price_history(db, "AAPL")
    assert [row["Close"] for row in history] == [103.0, 105.0]
    assert history[-1]["Date"] == "2024-01-03T00:00:00+00:00"

    assert db_timescale.fetch_price_history(db, "AAPL", limit=1)[0]["Close"] == 105.0
    assert len(db_timescale.fetch_price_history(db, "AAPL", since_days=36500)) == 2

    assert db_timescale.insert_price_history_rows(db, [rows[0]]) == 1
    db.commit()
    assert len(db_timescale.fetch_price_history(db, "AAPL")) == 2


def test_fundamentals_roundtrip(db):
    older = datetime(2024, 1, 1, tzinfo=UTC)
    newer = datetime(2024, 1, 2, tzinfo=UTC)
    with db.cursor() as cur:
        cur.execute(
            "INSERT INTO fundamentals "
            "(ticker, fetched_at, short_name, sector, market_cap, "
            "ex_dividend_date, raw_info) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            ("AAPL", older, "Apple Old", "Technology", 100, older, Json({"v": 1})),
        )
        cur.execute(
            "INSERT INTO fundamentals "
            "(ticker, fetched_at, short_name, sector, market_cap, "
            "ex_dividend_date, raw_info) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            ("AAPL", newer, "Apple New", "Technology", 200, newer, Json({"v": 2})),
        )
        cur.execute(
            "INSERT INTO fundamentals "
            "(ticker, fetched_at, short_name, sector, market_cap, raw_info) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            ("MSFT", newer, "Microsoft", "Technology", 300, Json({"v": 3})),
        )
    db.commit()

    latest = db_timescale.fetch_latest_fundamentals(db, "AAPL")
    assert latest is not None
    assert latest["short_name"] == "Apple New"
    assert latest["fetched_at"] == newer.isoformat()
    assert latest["ex_dividend_date"] == newer.isoformat()

    bulk = db_timescale.fetch_latest_fundamentals_bulk(
        db, ["aapl", "MSFT", "MISSING", ""]
    )
    assert set(bulk) == {"AAPL", "MSFT"}
    assert bulk["AAPL"]["short_name"] == "Apple New"
    assert bulk["MSFT"]["market_cap"] == 300

    assert db_timescale.list_fundamental_tickers(db) == ["AAPL", "MSFT"]


def test_technical_indicators_roundtrip(db):
    dates = [
        datetime(2024, 1, 1, tzinfo=UTC) + timedelta(days=index) for index in range(3)
    ]
    rows = [
        (
            "AAPL",
            date,
            10.0 + index,
            20.0 + index,
            30.0 + index,
            40.0 + index,
            50.0 + index,
            60.0 + index,
            70.0 + index,
            80.0 + index,
            90.0 + index,
            100.0 + index,
            1.5 + index,
        )
        for index, date in enumerate(dates)
    ]
    with db.cursor() as cur:
        execute_values(
            cur,
            "INSERT INTO technical_indicators "
            "(ticker, date, sma_20, sma_50, rsi_14, macd, macd_signal, "
            "macd_histogram, bb_upper, bb_middle, bb_lower, volume_avg_20, "
            "volume_ratio) VALUES %s",
            rows,
        )
    db.commit()

    indicators = db_timescale.fetch_technical_indicators(db, "AAPL")
    assert [row["date"] for row in indicators] == [
        "2024-01-01T00:00:00+00:00",
        "2024-01-02T00:00:00+00:00",
        "2024-01-03T00:00:00+00:00",
    ]
    assert indicators[-1]["sma_20"] == 12.0

    latest = db_timescale.fetch_latest_technical_indicators(db, "AAPL")
    assert latest is not None
    assert latest["sma_50"] == 22.0
    assert latest["volume_ratio"] == 3.5
    assert db_timescale.fetch_latest_technical_indicators(db, "MISSING") is None


def _price_frame(dates, closes):
    return pd.DataFrame(
        {
            "Open": closes,
            "High": [value + 1 for value in closes],
            "Low": [value - 1 for value in closes],
            "Close": closes,
            "Volume": [1000 * (index + 1) for index in range(len(closes))],
            "Dividends": [0.0] * len(closes),
            "Stock Splits": [0.0] * len(closes),
        },
        index=pd.to_datetime(dates, utc=True),
    )


def test_daily_sync_prices_roundtrip(db):
    frame = _price_frame(["2024-01-02", "2024-01-03"], [100.0, 101.0])

    class FakeTicker:
        def __init__(self, ticker):
            self.ticker = ticker

        def history(self, **_kwargs):
            return frame

    with patch.object(sync.yf, "Ticker", side_effect=lambda ticker: FakeTicker(ticker)):
        assert sync.sync_prices(db, "AAPL") == 2

    assert sync.get_last_date(db, "AAPL") == datetime(2024, 1, 3, tzinfo=UTC)
    assert db_timescale.fetch_price_history(db, "AAPL")[-1]["Close"] == 101.0

    incremental = _price_frame(["2024-01-04"], [102.0])

    class IncrementalTicker:
        def __init__(self, ticker):
            self.ticker = ticker

        def history(self, **kwargs):
            assert kwargs["start"] == "2024-01-04"
            return incremental

    with patch.object(
        sync.yf, "Ticker", side_effect=lambda ticker: IncrementalTicker(ticker)
    ):
        assert sync.sync_prices(db, "AAPL") == 1

    assert sync.get_last_date(db, "AAPL") == datetime(2024, 1, 4, tzinfo=UTC)


def test_daily_sync_fundamentals_roundtrip(db):
    info = {
        "regularMarketPrice": 123.0,
        "shortName": "Apple Inc.",
        "sector": "Technology",
        "marketCap": 999,
        "trailingPE": 25.5,
        "exDividendDate": 1704067200,
    }

    class FakeTicker:
        def __init__(self, ticker):
            self.ticker = ticker

        @property
        def info(self):
            return info

    with patch.object(sync.yf, "Ticker", side_effect=lambda ticker: FakeTicker(ticker)):
        assert sync.sync_fundamentals(db, "AAPL") is True

    row = db_timescale.fetch_latest_fundamentals(db, "AAPL")
    assert row is not None
    assert row["short_name"] == "Apple Inc."
    assert row["sector"] == "Technology"
    assert row["market_cap"] == 999
    assert row["trailing_pe"] == 25.5
    assert row["ex_dividend_date"].startswith("2024-01-01")


def test_daily_sync_recomputes_indicators(db):
    dates = [
        datetime(2024, 1, 1, tzinfo=UTC) + timedelta(days=index) for index in range(60)
    ]
    rows = [
        (
            "AAPL",
            date,
            100.0 + index,
            101.0 + index,
            99.0 + index,
            100.0 + index,
            1000 + index,
            0.0,
            0.0,
        )
        for index, date in enumerate(dates)
    ]
    assert db_timescale.insert_price_history_rows(db, rows) == 60
    db.commit()

    assert sync.recompute_indicators(db, "AAPL") > 0

    latest = db_timescale.fetch_latest_technical_indicators(db, "AAPL")
    assert latest is not None
    assert latest["sma_20"] is not None
    assert latest["volume_ratio"] is not None


def test_daily_sync_get_conn_uses_environment(pg_dsn):
    env = {
        "PGHOST": pg_dsn["host"],
        "PGPORT": str(pg_dsn["port"]),
        "PGDATABASE": pg_dsn["dbname"],
        "PGUSER": pg_dsn["user"],
        "PGPASSWORD": "",
    }
    with patch.dict(os.environ, env, clear=True):
        conn = sync.get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                assert cur.fetchone()[0] == 1
        finally:
            conn.close()


def test_check_health_against_live_server(pg_dsn):
    env = {
        "PGHOST": pg_dsn["host"],
        "PGPORT": str(pg_dsn["port"]),
        "PGDATABASE": pg_dsn["dbname"],
        "PGUSER": pg_dsn["user"],
        "PGPASSWORD": "",
    }
    with patch.dict(os.environ, env, clear=True):
        assert db_timescale.is_configured() is True
        assert db_timescale.check_health() == {"status": "ok"}

    bad = dict(env, PGPORT="1")
    with patch.dict(os.environ, bad, clear=True):
        result = db_timescale.check_health(timeout=1)
    assert result["status"] == "degraded"
    assert result["error"] == "database health check failed"

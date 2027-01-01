"""Offline edge-case tests for the ``python -m ml`` CLI entry point.

Complements tests/test_ml_train_cli.py (helper units, per-subcommand flows
driven through ``train._cli`` directly, and argv delegation) with
deterministic coverage of the argument surface reached through
``ml/__main__.py``: help output for the top-level parser and every
subparser, missing and unknown subcommands, and invalid option values
(wrong types, missing values, and unknown flags). Every case runs the real
``if __name__ == "__main__"`` block in-process via ``runpy`` with a patched
``sys.argv``, so ``python -m ml ...`` semantics are exercised end to end.

Model training, the persisted model registry (the CLI's database-backed
index), and the yfinance live-fetch fallback are all mocked, so the suite
stays offline, deterministic, and fast.
"""

import json
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest

from ml import train

SUBCOMMANDS = ("train", "predict", "backtest", "registry")

HEAVY_NAMES = (
    "sample",
    "build",
    "fit",
    "predict",
    "fetch",
    "labelled",
    "backtest",
    "summarize",
    "list_models",
)


@pytest.fixture
def cli_mocks(monkeypatch):
    """Replace every heavy operation in ml.train with deterministic mocks.

    ``train_from_data`` (model fitting), ``registry.list_models`` (the
    persisted model index), and ``_fetch_live_payload`` (yfinance) are all
    stubbed, so no test trains a model, reads registry state from disk, or
    touches the network.
    """
    frame = pd.DataFrame({"Close": [1.0, 2.0, 3.0]})
    mocks = SimpleNamespace(
        frame=frame,
        sample=MagicMock(return_value=["AAA"]),
        build=MagicMock(return_value=frame),
        fit=MagicMock(),
        predict=MagicMock(return_value={"symbol": "AAA", "direction": "UP"}),
        fetch=MagicMock(return_value=[{"Close": 10}]),
        labelled=MagicMock(return_value=frame),
        backtest=MagicMock(return_value={"accuracy": 0.5}),
        summarize=MagicMock(return_value="SUMMARY"),
        list_models=MagicMock(return_value=[]),
    )
    monkeypatch.setattr(train, "_sample_universe", mocks.sample)
    monkeypatch.setattr(train, "build_training_frame", mocks.build)
    monkeypatch.setattr(train, "train_from_data", mocks.fit)
    monkeypatch.setattr(train, "predict_ticker", mocks.predict)
    monkeypatch.setattr(train, "_fetch_live_payload", mocks.fetch)
    monkeypatch.setattr(train.dataset, "labelled_frame_for_payload", mocks.labelled)
    monkeypatch.setattr(train, "run_backtest", mocks.backtest)
    monkeypatch.setattr(train, "summarize_metrics", mocks.summarize)
    monkeypatch.setattr(train.registry, "list_models", mocks.list_models)
    return mocks


@pytest.fixture
def help_width(monkeypatch):
    """Pin the terminal width so argparse help wrapping is deterministic."""
    monkeypatch.setenv("COLUMNS", "80")


def _run_main(monkeypatch, *argv):
    """Execute ``python -m ml <argv>`` in-process; return its exit code."""
    monkeypatch.setattr(sys, "argv", ["ml", *argv])
    try:
        runpy.run_module("ml", run_name="__main__")
    except SystemExit as exc:  # argparse help and usage errors exit here
        return exc.code
    return 0


def _assert_no_heavy_work(mocks):
    """Assert that none of the stubbed heavy operations ran."""
    for name in HEAVY_NAMES:
        getattr(mocks, name).assert_not_called()


# ---------------------------------------------------------------------------
# Help output: top level and every subparser
# ---------------------------------------------------------------------------


def test_top_level_help_lists_every_subcommand(
    monkeypatch, capsys, help_width, cli_mocks
):
    code = _run_main(monkeypatch, "--help")

    out = capsys.readouterr().out
    assert code == 0
    assert "usage: ml" in out
    assert "OOBIR ML price-direction tooling" in out
    for name in SUBCOMMANDS:
        assert name in out
    for description in (
        "Train and persist the model",
        "Predict a ticker's direction",
        "Walk-forward backtest a ticker",
        "List the models recorded in the persisted registry",
    ):
        assert description in out
    _assert_no_heavy_work(cli_mocks)


def test_train_help_lists_train_options(monkeypatch, capsys, help_width, cli_mocks):
    code = _run_main(monkeypatch, "train", "--help")

    out = capsys.readouterr().out
    assert code == 0
    assert "usage: ml train" in out
    for option in ("--universe", "--size", "--horizon", "--save", "--live"):
        assert option in out
    _assert_no_heavy_work(cli_mocks)


def test_predict_help_lists_options(monkeypatch, capsys, help_width, cli_mocks):
    code = _run_main(monkeypatch, "predict", "--help")

    out = capsys.readouterr().out
    assert code == 0
    assert "usage: ml predict" in out
    for option in ("--ticker", "--horizon", "--live"):
        assert option in out
    _assert_no_heavy_work(cli_mocks)


def test_backtest_help_lists_options(monkeypatch, capsys, help_width, cli_mocks):
    code = _run_main(monkeypatch, "backtest", "--help")

    out = capsys.readouterr().out
    assert code == 0
    assert "usage: ml backtest" in out
    for option in ("--ticker", "--horizon", "--live"):
        assert option in out
    _assert_no_heavy_work(cli_mocks)


def test_registry_help_lists_json_flag(monkeypatch, capsys, help_width, cli_mocks):
    code = _run_main(monkeypatch, "registry", "--help")

    out = capsys.readouterr().out
    assert code == 0
    assert "usage: ml registry" in out
    assert "--json" in out
    assert "emit the raw registry as JSON" in out
    _assert_no_heavy_work(cli_mocks)


# ---------------------------------------------------------------------------
# Missing and unknown subcommands
# ---------------------------------------------------------------------------


def test_missing_subcommand_exits_with_usage_error(monkeypatch, capsys, cli_mocks):
    code = _run_main(monkeypatch)

    err = capsys.readouterr().err
    assert code == 2
    assert "usage: ml" in err
    assert "the following arguments are required" in err
    assert "command" in err
    _assert_no_heavy_work(cli_mocks)


@pytest.mark.parametrize("name", ["bogus", "Train", "training"])
def test_unknown_subcommand_exits_with_invalid_choice(
    monkeypatch, capsys, cli_mocks, name
):
    code = _run_main(monkeypatch, name)

    err = capsys.readouterr().err
    assert code == 2
    assert "invalid choice" in err
    assert name in err
    for known in SUBCOMMANDS:
        assert known in err
    _assert_no_heavy_work(cli_mocks)


# ---------------------------------------------------------------------------
# Invalid option values
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("subcommand", ["predict", "backtest"])
def test_missing_required_ticker_exits(monkeypatch, capsys, cli_mocks, subcommand):
    code = _run_main(monkeypatch, subcommand)

    err = capsys.readouterr().err
    assert code == 2
    assert f"ml {subcommand}" in err
    assert "--ticker" in err
    assert "required" in err
    _assert_no_heavy_work(cli_mocks)


@pytest.mark.parametrize(
    ("argv", "option"),
    [
        (["train", "--size", "abc"], "--size"),
        (["train", "--horizon", "1.5"], "--horizon"),
        (["predict", "--ticker", "AAA", "--horizon", "zz"], "--horizon"),
        (["backtest", "--ticker", "AAA", "--horizon", ""], "--horizon"),
    ],
)
def test_non_integer_option_exits(monkeypatch, capsys, cli_mocks, argv, option):
    code = _run_main(monkeypatch, *argv)

    err = capsys.readouterr().err
    assert code == 2
    assert option in err
    assert "invalid int value" in err
    _assert_no_heavy_work(cli_mocks)


def test_option_missing_its_value_exits(monkeypatch, capsys, cli_mocks):
    code = _run_main(monkeypatch, "backtest", "--ticker")

    err = capsys.readouterr().err
    assert code == 2
    assert "--ticker" in err
    assert "expected one argument" in err
    _assert_no_heavy_work(cli_mocks)


def test_unknown_option_exits(monkeypatch, capsys, cli_mocks):
    code = _run_main(monkeypatch, "predict", "--ticker", "AAA", "--nope")

    err = capsys.readouterr().err
    assert code == 2
    assert "--nope" in err
    assert "unrecognized arguments" in err
    _assert_no_heavy_work(cli_mocks)


def test_negative_size_parses_as_integer(monkeypatch, capsys, cli_mocks):
    # argparse accepts the negative integer; value validation belongs to
    # _sample_universe, which is mocked here.
    code = _run_main(monkeypatch, "train", "--size", "-1")

    assert code == 0
    cli_mocks.sample.assert_called_once_with(-1)


# ---------------------------------------------------------------------------
# Parsed arguments are routed with the right types and flags
# ---------------------------------------------------------------------------


def test_predict_defaults(monkeypatch, capsys, cli_mocks):
    code = _run_main(monkeypatch, "predict", "--ticker", "AAA")

    assert code == 0
    cli_mocks.predict.assert_called_once_with("AAA", None, live=False)
    assert json.loads(capsys.readouterr().out) == {
        "symbol": "AAA",
        "direction": "UP",
    }


def test_predict_passes_horizon_and_live_flag(monkeypatch, capsys, cli_mocks):
    code = _run_main(
        monkeypatch, "predict", "--ticker", "AAA", "--horizon", "2", "--live"
    )

    assert code == 0
    cli_mocks.predict.assert_called_once_with("AAA", 2, live=True)


def test_train_defaults(monkeypatch, capsys, cli_mocks):
    code = _run_main(monkeypatch, "train")

    assert code == 0
    cli_mocks.sample.assert_called_once_with(None)
    cli_mocks.build.assert_called_once_with(["AAA"], None, live=False)
    cli_mocks.fit.assert_called_once_with(cli_mocks.frame, None)
    cli_mocks.fit.return_value.save.assert_not_called()
    assert "Built dataset from 1 tickers: 3 rows" in capsys.readouterr().out


def test_train_passes_every_option(monkeypatch, capsys, cli_mocks):
    code = _run_main(
        monkeypatch,
        "train",
        "--universe",
        "custom",
        "--size",
        "3",
        "--horizon",
        "5",
        "--save",
        "--live",
    )

    assert code == 0
    cli_mocks.sample.assert_called_once_with(3)
    cli_mocks.build.assert_called_once_with(["AAA"], 5, live=True)
    cli_mocks.fit.assert_called_once_with(cli_mocks.frame, 5)
    cli_mocks.fit.return_value.save.assert_called_once_with()


def test_backtest_reads_stored_payload_and_parsed_horizon(
    monkeypatch, capsys, cli_mocks, tmp_path
):
    payload = [{"Close": 10}]
    history = tmp_path / "AAA_price_history_all.json"
    history.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(train, "_historical_path", lambda ticker: str(history))

    code = _run_main(monkeypatch, "backtest", "--ticker", "AAA", "--horizon", "3")

    assert code == 0
    cli_mocks.fetch.assert_not_called()
    cli_mocks.labelled.assert_called_once_with(payload, 3)
    cli_mocks.backtest.assert_called_once_with(cli_mocks.frame, horizon=3)
    cli_mocks.summarize.assert_called_once_with({"accuracy": 0.5})
    assert "SUMMARY" in capsys.readouterr().out


def test_backtest_live_flag_falls_back_to_fetch(
    monkeypatch, capsys, cli_mocks, tmp_path
):
    monkeypatch.setattr(
        train, "_historical_path", lambda ticker: str(tmp_path / "absent.json")
    )

    code = _run_main(monkeypatch, "backtest", "--ticker", "AAA", "--live")

    assert code == 0
    cli_mocks.fetch.assert_called_once_with("AAA")
    cli_mocks.labelled.assert_called_once_with([{"Close": 10}], None)
    cli_mocks.backtest.assert_called_once_with(cli_mocks.frame, horizon=None)
    assert "SUMMARY" in capsys.readouterr().out


def test_registry_empty_reports_no_models(monkeypatch, capsys, cli_mocks):
    code = _run_main(monkeypatch, "registry")

    assert code == 0
    assert "No models registered." in capsys.readouterr().out


def test_registry_prints_one_line_per_entry(monkeypatch, capsys, cli_mocks):
    cli_mocks.list_models.return_value = [
        {
            "version": "v2",
            "model_name": "logistic",
            "trained_on": "2026-01-02",
            "artifact": "model.joblib",
        },
        {
            "version": "v1",
            "model_name": "linear",
            "trained_on": "2026-01-01",
            "artifact": "model.joblib",
        },
    ]

    code = _run_main(monkeypatch, "registry")

    assert code == 0
    out = capsys.readouterr().out
    assert "v2  logistic  2026-01-02  model.joblib" in out
    assert "v1  linear  2026-01-01  model.joblib" in out
    assert out.index("v2") < out.index("v1")


def test_registry_json_flag_emits_raw_list(monkeypatch, capsys, cli_mocks):
    entries = [
        {
            "version": "v1",
            "model_name": "linear",
            "trained_on": "2026-01-01",
            "artifact": "model.joblib",
        }
    ]
    cli_mocks.list_models.return_value = entries

    code = _run_main(monkeypatch, "registry", "--json")

    assert code == 0
    assert json.loads(capsys.readouterr().out) == entries

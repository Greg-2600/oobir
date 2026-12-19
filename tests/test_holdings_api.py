"""Server copies of portfolio, watchlist, and dividend holdings."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import TestClient as RawClient

import flow_api
import holdings_store

ADDED = "2026-12-11T21:00:00.000Z"
LATER = "2026-12-11T22:00:00.000Z"
ALERT_ID = "123e4567-e89b-42d3-a456-426614174000"


@pytest.fixture(autouse=True)
def holdings_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    path = tmp_path / "holdings.json"
    monkeypatch.setenv("OOBIR_HOLDINGS_PATH", str(path))
    return path


def _position(
    ticker: str = "AAPL",
    shares: float = 10,
    cost: float = 150,
    added: str = ADDED,
) -> dict[str, object]:
    return {
        "ticker": ticker,
        "shares": shares,
        "costBasis": cost,
        "addedAt": added,
    }


def _alert(
    alert_type: str = "price_above", threshold: float = 200
) -> dict[str, object]:
    return {
        "id": ALERT_ID,
        "type": alert_type,
        "threshold": threshold,
        "enabled": True,
        "createdAt": ADDED,
    }


def _watch(ticker: str = "MSFT", alerts: list[dict[str, object]] | None = None) -> dict:
    return {"ticker": ticker, "addedAt": ADDED, "alerts": alerts or []}


def test_get_missing_list_is_empty(holdings_file: Path) -> None:
    response = TestClient(flow_api.app).get("/api/holdings/portfolio")

    assert response.status_code == 200
    assert response.json() == {"kind": "portfolio", "updated_at": None, "items": []}
    assert not holdings_file.exists()


def test_put_replaces_one_kind_and_keeps_the_others(holdings_file: Path) -> None:
    client = TestClient(flow_api.app)
    portfolio = client.put(
        "/api/holdings/portfolio",
        json={"items": [_position(shares=4), _position("MSFT", shares=2, cost=90)]},
    )
    watchlist = client.put(
        "/api/holdings/watchlist",
        json={"items": [_watch(alerts=[_alert()])]},
    )

    assert portfolio.status_code == 200
    assert watchlist.status_code == 200
    stored = json.loads(holdings_file.read_text(encoding="utf-8"))
    assert [item["ticker"] for item in stored["portfolio"]["items"]] == ["AAPL", "MSFT"]
    assert stored["watchlist"]["items"][0]["alerts"][0]["type"] == "price_above"
    again = client.get("/api/holdings/portfolio")
    assert again.json()["items"][0]["shares"] == 4
    assert again.json()["updated_at"] == portfolio.json()["updated_at"]
    mode = holdings_file.stat().st_mode & 0o777
    assert mode == 0o600


def test_put_dedupes_symbols_and_dividend_lots() -> None:
    client = TestClient(flow_api.app)
    portfolio = client.put(
        "/api/holdings/portfolio",
        json={
            "items": [
                _position(shares=1),
                _position("MSFT"),
                _position(shares=9, cost=10),
            ]
        },
    )
    dividends = client.put(
        "/api/holdings/dividends",
        json={
            "items": [
                _position(added=ADDED),
                _position(added=LATER, shares=3),
                _position(added=ADDED, shares=8),
            ]
        },
    )

    assert portfolio.status_code == 200
    assert [(item["ticker"], item["shares"]) for item in portfolio.json()["items"]] == [
        ("AAPL", 9),
        ("MSFT", 10),
    ]
    assert [
        (item["addedAt"], item["shares"]) for item in dividends.json()["items"]
    ] == [
        (ADDED, 8),
        (LATER, 3),
    ]


def test_empty_list_clears_a_saved_kind() -> None:
    client = TestClient(flow_api.app)
    client.put("/api/holdings/portfolio", json={"items": [_position()]})
    cleared = client.put("/api/holdings/portfolio", json={"items": []})

    assert cleared.status_code == 200
    assert cleared.json()["items"] == []
    assert client.get("/api/holdings/portfolio").json()["items"] == []


@pytest.mark.parametrize(
    ("kind", "payload", "status", "detail"),
    [
        ("notes", {"items": []}, 404, "Unknown holdings kind."),
        ("portfolio", {"items": [], "note": "x"}, 422, "only items"),
        ("portfolio", {"items": {}}, 422, "does not contain a list"),
        ("portfolio", {"items": ["AAPL"]}, 422, "not a valid record"),
        ("portfolio", {"items": [_position(ticker="aapl")]}, 422, "uppercase ticker"),
        ("portfolio", {"items": [_position(shares=0)]}, 422, "greater than zero"),
        ("portfolio", {"items": [_position(shares=True)]}, 422, "not a number"),
        ("portfolio", {"items": [_position(cost=-1)]}, 422, "negative"),
        (
            "portfolio",
            {"items": [{**_position(), "note": 1}]},
            422,
            "unexpected fields",
        ),
        (
            "portfolio",
            {"items": [_position(added="2026-12-11T21:00:00Z")]},
            422,
            "invalid date",
        ),
        (
            "watchlist",
            {"items": [_watch(alerts=[_alert("price_above", -1)])]},
            422,
            "negative",
        ),
        (
            "watchlist",
            {"items": [_watch(alerts=[{**_alert(), "note": 1}])]},
            422,
            "unexpected fields",
        ),
        (
            "watchlist",
            {"items": [_watch(alerts=[_alert()] * 21)]},
            422,
            "too many alerts",
        ),
    ],
)
def test_rejected_payloads(
    kind: str, payload: dict[str, object], status: int, detail: str
) -> None:
    response = TestClient(flow_api.app).put(f"/api/holdings/{kind}", json=payload)

    assert response.status_code == status
    assert detail in response.json()["detail"]


def test_invalid_json_is_rejected() -> None:
    response = TestClient(flow_api.app).put(
        "/api/holdings/portfolio",
        content=b"{",
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "This request is not valid JSON."


def test_pct_down_alert_may_be_negative() -> None:
    response = TestClient(flow_api.app).put(
        "/api/holdings/watchlist",
        json={"items": [_watch(alerts=[_alert("pct_change_down", -4)])]},
    )

    assert response.status_code == 200
    assert response.json()["items"][0]["alerts"][0]["threshold"] == -4


def test_too_many_holdings_and_too_large_a_body() -> None:
    client = TestClient(flow_api.app)
    crowded = client.put(
        "/api/holdings/portfolio",
        json={"items": [_position(ticker=f"T{index:03d}") for index in range(501)]},
    )
    huge = client.put(
        "/api/holdings/portfolio",
        content=b" " * (holdings_store.MAX_BYTES + 1),
        headers={"Content-Type": "application/json"},
    )

    assert crowded.status_code == 422
    assert "too many holdings" in crowded.json()["detail"]
    assert huge.status_code == 422
    assert "too large" in huge.json()["detail"]
    assert "T000" not in crowded.json()["detail"]


def test_unknown_kind_and_corrupt_file_hide_internals(holdings_file: Path) -> None:
    client = TestClient(flow_api.app)
    missing = client.get("/api/holdings/positions")
    holdings_file.write_text("{", encoding="utf-8")
    corrupt = client.get("/api/holdings/portfolio")

    assert missing.status_code == 404
    assert corrupt.status_code == 500
    assert corrupt.json()["detail"] == "Internal server error"
    assert "{" not in corrupt.json()["detail"]
    assert "holdings.json" not in corrupt.json()["detail"]


def test_holdings_require_an_api_key() -> None:
    response = RawClient(flow_api.app).get(
        "/api/holdings/portfolio", headers={"X-API-Key": ""}
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Missing X-API-Key header"


def test_default_holdings_path_is_the_working_directory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OOBIR_HOLDINGS_PATH", raising=False)

    assert holdings_store.holdings_path() == Path("holdings.json")


def test_blank_or_non_object_files_do_not_leak(holdings_file: Path) -> None:
    client = TestClient(flow_api.app)
    holdings_file.write_text(" \n", encoding="utf-8")
    blank = client.get("/api/holdings/portfolio")
    holdings_file.write_text("[]", encoding="utf-8")
    listed = client.get("/api/holdings/watchlist")

    assert blank.status_code == 200
    assert blank.json()["items"] == []
    assert listed.status_code == 500
    assert listed.json()["detail"] == "Internal server error"


def test_unwritable_store_is_a_generic_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(holdings_store, "_write_file", explode)
    response = TestClient(flow_api.app).put(
        "/api/holdings/portfolio", json={"items": [_position()]}
    )

    assert response.status_code == 500
    assert response.json()["detail"] == "Internal server error"
    assert "disk full" not in response.text


@pytest.mark.parametrize(
    ("kind", "item", "detail"),
    [
        (
            "portfolio",
            {key: value for key, value in _position().items() if key != "costBasis"},
            "missing costBasis",
        ),
        ("portfolio", {**_position(), "ticker": 12}, "not text"),
        (
            "portfolio",
            {**_position(), "addedAt": "2026-02-31T00:00:00.000Z"},
            "invalid date",
        ),
        ("watchlist", {**_watch(), "alerts": "none"}, "not a list"),
        (
            "watchlist",
            {key: value for key, value in _watch().items() if key != "alerts"},
            "missing alerts",
        ),
        ("watchlist", {**_watch(), "ticker": "msft"}, "uppercase ticker"),
        (
            "watchlist",
            {**_watch(), "addedAt": "2026-02-31T00:00:00.000Z"},
            "invalid date",
        ),
        ("watchlist", {**_watch(), "alerts": ["x"]}, "not a valid record"),
        (
            "watchlist",
            {**_watch(), "alerts": [{**_alert(), "id": "nope"}]},
            "invalid id",
        ),
        (
            "watchlist",
            {**_watch(), "alerts": [{**_alert(), "type": "moon"}]},
            "unknown alert",
        ),
        (
            "watchlist",
            {**_watch(), "alerts": [{**_alert(), "enabled": 1}]},
            "not true or false",
        ),
        (
            "watchlist",
            {**_watch(), "alerts": [{**_alert(), "createdAt": "yesterday"}]},
            "invalid date",
        ),
    ],
)
def test_item_validation_messages(
    kind: str, item: dict[str, object], detail: str
) -> None:
    response = TestClient(flow_api.app).put(
        f"/api/holdings/{kind}", json={"items": [item]}
    )

    assert response.status_code == 422
    assert detail in response.json()["detail"]


def test_non_finite_numbers_are_rejected() -> None:
    item = _position()
    item["shares"] = float("nan")

    with pytest.raises(holdings_store.HoldingsError, match="non-finite"):
        holdings_store.validate_items("portfolio", [item])


def test_ticker_symbols_use_the_shared_pattern() -> None:
    response = TestClient(flow_api.app).put(
        "/api/holdings/portfolio",
        json={"items": [_position(ticker="BRK.B"), _position(ticker="^GSPC")]},
    )

    assert response.status_code == 200
    assert [item["ticker"] for item in response.json()["items"]] == ["BRK.B", "^GSPC"]

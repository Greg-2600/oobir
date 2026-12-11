"""File-backed portfolio, watchlist, and dividend holdings.

The three lists share one JSON document. This is not a database table and
does not change the Postgres schema. ``OOBIR_HOLDINGS_PATH`` selects the
file. The default is ``holdings.json`` in the working directory.
"""

from __future__ import annotations

import fcntl
import json
import math
import os
import re
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import api_errors

MAX_ITEMS = 500
MAX_BYTES = 256 * 1024
MAX_ALERTS = 20
KINDS = ("portfolio", "watchlist", "dividends")
POSITION_FIELDS = ("ticker", "shares", "costBasis", "addedAt")
WATCHLIST_FIELDS = ("ticker", "addedAt", "alerts")
ALERT_FIELDS = ("id", "type", "threshold", "enabled", "createdAt")
ALERT_RULES = {
    "price_above": "nonnegative",
    "price_below": "nonnegative",
    "pct_change_up": "nonnegative",
    "pct_change_down": "any",
    "rsi_above": "nonnegative",
    "rsi_below": "nonnegative",
}
ISO_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
UUID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
)

_THREAD_LOCKS: dict[str, threading.Lock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()


class HoldingsError(Exception):
    """A holdings payload the client can correct."""

    def __init__(self, detail: str, status_code: int = 422) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


class HoldingsStoreError(Exception):
    """The holdings file could not be read or written."""


def holdings_path() -> Path:
    """Return the JSON file that stores every holdings list."""
    raw = os.environ.get("OOBIR_HOLDINGS_PATH", "").strip()
    if raw:
        return Path(raw)
    return Path("holdings.json")


def utc_stamp() -> str:
    """Return a UTC timestamp that sorts in time order as text."""
    now = datetime.now(UTC)
    millis = now.microsecond // 1000
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{millis:03d}Z"


def _label(kind: str, index: int) -> str:
    noun = "Ticker" if kind == "watchlist" else "Holding"
    return f"{noun} {index + 1}"


def _field_error(value: dict[str, object], expected: tuple[str, ...]) -> str:
    for key in value:
        if key not in expected:
            return "has unexpected fields."
    for key in expected:
        if key not in value:
            return f"is missing {key}."
    return ""


def _check_symbol(value: object, label: str) -> str:
    if not isinstance(value, str):
        return f"{label} has a symbol that is not text."
    if value != value.upper() or api_errors.SYMBOL_PATTERN.fullmatch(value) is None:
        return f"{label} has a symbol that is not an uppercase ticker."
    return ""


def _check_number(value: object, label: str, field: str, rule: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return f"{label} has a {field} value that is not a number."
    if not math.isfinite(float(value)):
        return f"{label} has a non-finite {field} value."
    if rule != "any" and float(value) < 0:
        return f"{label} has a negative {field} value."
    if rule == "positive" and float(value) == 0:
        return f"{label} has a {field} value that must be greater than zero."
    return ""


def _is_canonical_iso(value: object) -> bool:
    if not isinstance(value, str) or ISO_TIME.fullmatch(value) is None:
        return False
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ")
    except ValueError:
        return False
    millis = parsed.microsecond // 1000
    rendered = parsed.strftime("%Y-%m-%dT%H:%M:%S.") + f"{millis:03d}Z"
    return rendered == value


def _validate_position(item: dict[str, object], label: str) -> dict[str, object]:
    keys = _field_error(item, POSITION_FIELDS)
    if keys:
        raise HoldingsError(f"{label} {keys}")
    symbol_error = _check_symbol(item["ticker"], label)
    if symbol_error:
        raise HoldingsError(symbol_error)
    shares_error = _check_number(item["shares"], label, "shares", "positive")
    if shares_error:
        raise HoldingsError(shares_error)
    cost_error = _check_number(item["costBasis"], label, "cost basis", "nonnegative")
    if cost_error:
        raise HoldingsError(cost_error)
    if not _is_canonical_iso(item["addedAt"]):
        raise HoldingsError(f"{label} has an invalid date.")
    return {
        "ticker": item["ticker"],
        "shares": item["shares"],
        "costBasis": item["costBasis"],
        "addedAt": item["addedAt"],
    }


def _validate_alert(alert: object, label: str) -> dict[str, object]:
    if not isinstance(alert, dict):
        raise HoldingsError(f"{label} is not a valid record.")
    keys = _field_error(alert, ALERT_FIELDS)
    if keys:
        raise HoldingsError(f"{label} {keys}")
    alert_id = alert["id"]
    if not isinstance(alert_id, str) or UUID_PATTERN.fullmatch(alert_id) is None:
        raise HoldingsError(f"{label} has an invalid id.")
    alert_type = alert["type"]
    if not isinstance(alert_type, str) or alert_type not in ALERT_RULES:
        raise HoldingsError(f"{label} has an unknown alert type.")
    threshold_error = _check_number(
        alert["threshold"], label, "threshold", ALERT_RULES[alert_type]
    )
    if threshold_error:
        raise HoldingsError(threshold_error)
    if not isinstance(alert["enabled"], bool):
        raise HoldingsError(f"{label} has an enabled value that is not true or false.")
    if not _is_canonical_iso(alert["createdAt"]):
        raise HoldingsError(f"{label} has an invalid date.")
    return {
        "id": alert_id,
        "type": alert_type,
        "threshold": alert["threshold"],
        "enabled": alert["enabled"],
        "createdAt": alert["createdAt"],
    }


def _validate_watchlist(item: dict[str, object], label: str) -> dict[str, object]:
    keys = _field_error(item, WATCHLIST_FIELDS)
    if keys:
        raise HoldingsError(f"{label} {keys}")
    symbol_error = _check_symbol(item["ticker"], label)
    if symbol_error:
        raise HoldingsError(symbol_error)
    if not _is_canonical_iso(item["addedAt"]):
        raise HoldingsError(f"{label} has an invalid date.")
    alerts = item["alerts"]
    if not isinstance(alerts, list):
        raise HoldingsError(f"{label} has alerts that are not a list.")
    if len(alerts) > MAX_ALERTS:
        raise HoldingsError(f"{label} has too many alerts.")
    copied = [
        _validate_alert(alert, f"{label} alert {index + 1}")
        for index, alert in enumerate(alerts)
    ]
    return {"ticker": item["ticker"], "addedAt": item["addedAt"], "alerts": copied}


def _item_key(kind: str, item: dict[str, object]) -> str:
    ticker = item.get("ticker")
    symbol = ticker if isinstance(ticker, str) else ""
    if kind == "dividends":
        added = item.get("addedAt")
        date = added if isinstance(added, str) else ""
        return f"{symbol}\n{date}"
    return symbol


def _dedupe(kind: str, items: list[dict[str, object]]) -> list[dict[str, object]]:
    order: list[str] = []
    values: dict[str, dict[str, object]] = {}
    for item in items:
        key = _item_key(kind, item)
        if key not in values:
            order.append(key)
        values[key] = item
    return [values[key] for key in order]


def validate_items(kind: str, items: object) -> list[dict[str, object]]:
    """Return a canonical list or raise ``HoldingsError``."""
    if kind not in KINDS:
        raise HoldingsError("Unknown holdings kind.", status_code=404)
    if not isinstance(items, list):
        raise HoldingsError("This request does not contain a list of holdings.")
    if len(items) > MAX_ITEMS:
        raise HoldingsError("This list has too many holdings to save.")
    normalized: list[dict[str, object]] = []
    for index, item in enumerate(items):
        label = _label(kind, index)
        if not isinstance(item, dict):
            raise HoldingsError(f"{label} is not a valid record.")
        if kind == "watchlist":
            normalized.append(_validate_watchlist(item, label))
        else:
            normalized.append(_validate_position(item, label))
    return _dedupe(kind, normalized)


def _thread_lock(path: Path) -> threading.Lock:
    key = str(path.expanduser().absolute())
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _THREAD_LOCKS[key] = lock
        return lock


@contextmanager
def _file_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = Path(str(path) + ".lock")
    thread_lock = _thread_lock(path)
    with thread_lock:
        handle = lock_path.open("a+", encoding="utf-8")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def _read_file(path: Path) -> dict[str, object]:
    if not path.exists():
        return {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise HoldingsStoreError("unreadable") from exc
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise HoldingsStoreError("corrupt") from exc
    if not isinstance(data, dict):
        raise HoldingsStoreError("corrupt")
    return data


def _write_file(path: Path, data: dict[str, object]) -> None:
    payload = json.dumps(data, separators=(",", ":"), sort_keys=True)
    descriptor, temp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=f"{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_name, 0o600)
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _entry(data: dict[str, object], kind: str) -> dict[str, object]:
    raw = data.get(kind)
    if not isinstance(raw, dict):
        return {"updated_at": None, "items": []}
    items = raw.get("items")
    updated = raw.get("updated_at")
    return {
        "updated_at": updated if isinstance(updated, str) else None,
        "items": items if isinstance(items, list) else [],
    }


def read_kind(kind: str, path: Path | None = None) -> dict[str, object]:
    """Return one list. A missing file is an empty list."""
    if kind not in KINDS:
        raise HoldingsError("Unknown holdings kind.", status_code=404)
    target = holdings_path() if path is None else path
    with _file_lock(target):
        stored = _entry(_read_file(target), kind)
    return {"kind": kind, "updated_at": stored["updated_at"], "items": stored["items"]}


def replace_kind(
    kind: str, items: object, path: Path | None = None
) -> dict[str, object]:
    """Replace one list and leave the other two lists in place."""
    normalized = validate_items(kind, items)
    target = holdings_path() if path is None else path
    stamp = utc_stamp()
    with _file_lock(target):
        data = _read_file(target)
        stored: dict[str, object] = {}
        for name in KINDS:
            if name == kind:
                continue
            current = data.get(name)
            if isinstance(current, dict):
                stored[name] = current
        stored[kind] = {"updated_at": stamp, "items": normalized}
        try:
            _write_file(target, stored)
        except OSError as exc:
            raise HoldingsStoreError("unwritable") from exc
    return {"kind": kind, "updated_at": stamp, "items": normalized}

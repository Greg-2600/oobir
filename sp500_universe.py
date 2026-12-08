"""Load the current S&P 500 constituent list.

The list is fetched from the public Wikipedia page "List of S&P 500 companies"
as wikitext. If the fetch fails, times out, or returns an implausible number of
symbols, the checked in ``sp500_tickers.txt`` file is used instead. No API key
or extra dependency is required.
"""

from __future__ import annotations

import os
import re
import urllib.request

WIKIPEDIA_URL = (
    "https://en.wikipedia.org/w/index.php?title=List_of_S%26P_500_companies&action=raw"
)
USER_AGENT = "oobir-sp500/1.0 (https://github.com/Greg-2600/oobir)"

FALLBACK_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "sp500_tickers.txt"
)

MIN_CONSTITUENTS = 480
MAX_CONSTITUENTS = 520

_SYMBOL_PATTERN = re.compile(r"^[A-Z][A-Z0-9-]*$")
_TEMPLATE_PATTERN = re.compile(r"\{\{([^{}]*)\}\}")
_LINK_PATTERN = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
_COMMENT_PATTERN = re.compile(r"<!--.*?-->", re.DOTALL)
_TAG_PATTERN = re.compile(r"<[^>]+>")


def normalize_symbol(symbol: str) -> str:
    """Return the Yahoo form of a symbol (uppercase, dots become hyphens)."""
    return symbol.strip().upper().replace(".", "-")


def _normalize_symbols(symbols) -> list[str]:
    normalized = {normalize_symbol(symbol) for symbol in symbols}
    normalized.discard("")
    return sorted(normalized)


def load_fallback() -> list[str]:
    """Read and normalize the checked in fallback ticker list."""
    with open(FALLBACK_PATH, encoding="utf-8") as handle:
        return _normalize_symbols(handle.read().splitlines())


def fetch_wikipedia(timeout: float = 10) -> str:
    """Fetch the raw wikitext of the S&P 500 constituents page."""
    request = urllib.request.Request(WIKIPEDIA_URL, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8")


def _first_cell(row: str) -> str | None:
    """Return the first cell of a wikitext table row, or None for a header."""
    for line in row.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("!"):
            return None
        if not stripped.startswith("|"):
            # Row attributes such as a style before the first cell.
            continue
        cell = stripped.lstrip("|").strip()
        if not cell:
            continue
        return cell.split("||", 1)[0].strip()
    return None


def _symbol_from_cell(cell: str) -> str:
    """Extract one symbol from a table cell."""
    cell = _COMMENT_PATTERN.sub("", cell).strip()
    if not cell:
        return ""

    template = _TEMPLATE_PATTERN.search(cell)
    if template:
        candidate = template.group(1).split("|")[-1].strip()
    else:
        candidate = cell

    link = _LINK_PATTERN.search(candidate)
    if link:
        candidate = link.group(1)

    candidate = _TAG_PATTERN.sub("", candidate).strip().strip("'").strip()
    symbol = normalize_symbol(candidate)
    return symbol if _SYMBOL_PATTERN.fullmatch(symbol) else ""


def parse_constituents(wikitext: str) -> list[str]:
    """Parse symbols from the wikitable with id="constituents"."""
    start = wikitext.find('id="constituents"')
    if start == -1:
        return []
    end = wikitext.find("\n|}", start)
    if end == -1:
        return []

    symbols = []
    for row in wikitext[start:end].split("\n|-")[1:]:
        cell = _first_cell(row)
        if cell is None:
            continue
        symbol = _symbol_from_cell(cell)
        if symbol:
            symbols.append(symbol)
    return _normalize_symbols(symbols)


def get_sp500_tickers() -> tuple[list[str], str]:
    """Return the constituent symbols and the source used.

    The source is ``"wikipedia"`` when the live page parsed successfully and
    ``"fallback"`` otherwise. Network errors never propagate. Set
    ``OOBIR_SP500_SOURCE=fallback`` to always use the checked in list.
    """
    source = os.environ.get("OOBIR_SP500_SOURCE", "auto").strip().lower()
    if source != "fallback":
        try:
            tickers = parse_constituents(fetch_wikipedia())
        except Exception:
            tickers = []
        if MIN_CONSTITUENTS <= len(tickers) <= MAX_CONSTITUENTS:
            return tickers, "wikipedia"
    return load_fallback(), "fallback"

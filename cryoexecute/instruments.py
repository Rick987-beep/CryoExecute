"""
Instrument kind detection and venue symbol normalization.

Public qty is always in base coin; adapters convert to exchange units.
Kind is inferred from the symbol string so callers can pass exchange-native
names without an extra config knob.
"""

from __future__ import annotations

import re
from typing import Optional

# Deribit dated future: BTC-25DEC26 / ETH-28MAR25 (no strike / C|P suffix)
_DERIBIT_DATED_FUTURE = re.compile(
    r"^(BTC|ETH)-\d{1,2}[A-Z]{3}\d{2}$",
    re.IGNORECASE,
)
# Deribit linear dated: BTC_USDC-25DEC26
_DERIBIT_LINEAR_DATED = re.compile(
    r"^(BTC|ETH)_USDC-\d{1,2}[A-Z]{3}\d{2}$",
    re.IGNORECASE,
)
# Coincall option: BTCUSD-28MAR26-100000-C
_COINCALL_OPTION = re.compile(
    r"^[A-Z]+USD-\d{1,2}[A-Z]{3}\d{2}-\d+(\.\d+)?-[CP]$",
    re.IGNORECASE,
)
# Deribit option: BTC-28MAR26-100000-C
_DERIBIT_OPTION = re.compile(
    r"^(BTC|ETH)-\d{1,2}[A-Z]{3}\d{2}-\d+(\.\d+)?-[CP]$",
    re.IGNORECASE,
)

# Coincall display aliases → API symbols
_COINCALL_PERP_ALIASES = {
    "BTC-PERP": "BTCUSD",
    "ETH-PERP": "ETHUSD",
    "BTC_PERP": "BTCUSD",
    "ETH_PERP": "ETHUSD",
}

KIND_OPTION = "option"
KIND_PERPETUAL = "perpetual"
KIND_FUTURE = "future"


def normalize_symbol(symbol: str, exchange: Optional[str] = None) -> str:
    """Return the exchange API symbol (Coincall aliases → BTCUSD, etc.)."""
    if not symbol or not str(symbol).strip():
        raise ValueError("symbol must be a non-empty string")
    s = str(symbol).strip().upper()
    if exchange is None or exchange == "coincall":
        if s in _COINCALL_PERP_ALIASES:
            return _COINCALL_PERP_ALIASES[s]
    return s


def detect_kind(symbol: str, exchange: Optional[str] = None) -> str:
    """
    Classify ``symbol`` as ``option``, ``perpetual``, or ``future``.

    ``exchange`` is optional; when omitted, heuristics cover both venues.
    """
    s = normalize_symbol(symbol, exchange=exchange)

    if _DERIBIT_OPTION.match(s) or _COINCALL_OPTION.match(s):
        return KIND_OPTION

    if s.endswith("-PERPETUAL") or s.endswith("_USDC-PERPETUAL"):
        return KIND_PERPETUAL
    if "PERPETUAL" in s:
        return KIND_PERPETUAL

    # Coincall linear perps: BTCUSD / ETHUSD (no date/strike)
    if s in ("BTCUSD", "ETHUSD") or (
        exchange == "coincall" and s.endswith("USD") and "-" not in s
    ):
        return KIND_PERPETUAL

    if _DERIBIT_DATED_FUTURE.match(s) or _DERIBIT_LINEAR_DATED.match(s):
        return KIND_FUTURE

    # Fallback: option-like suffix
    if s.endswith("-C") or s.endswith("-P"):
        return KIND_OPTION

    raise ValueError(
        f"Cannot detect instrument kind for symbol {symbol!r}. "
        "Expected an option, perpetual, or dated future name."
    )


def is_derivative(symbol: str, exchange: Optional[str] = None) -> bool:
    """True for perpetuals and dated futures (not options)."""
    return detect_kind(symbol, exchange=exchange) in (KIND_PERPETUAL, KIND_FUTURE)


def is_deribit_inverse(symbol: str) -> bool:
    """
    True for Deribit coin-margined (inverse) futures/perps where API amount
    is USD notional.

    Linear USDC instruments and options return False.
    """
    s = normalize_symbol(symbol, exchange="deribit")
    if "_USDC" in s:
        return False
    kind = detect_kind(s, exchange="deribit")
    return kind in (KIND_PERPETUAL, KIND_FUTURE)


def price_currency_for(symbol: str, exchange: str) -> str:
    """Default result price currency for a filled order."""
    s = normalize_symbol(symbol, exchange=exchange)
    kind = detect_kind(s, exchange=exchange)
    if exchange == "deribit":
        if kind == KIND_OPTION:
            return "BTC" if s.startswith("BTC") else "ETH"
        if "_USDC" in s:
            return "USDC"
        return "USD"  # inverse futures/perps quote in USD
    # Coincall: options and perps both quote in USD
    return "USD"

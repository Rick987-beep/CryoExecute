"""
Convert user-facing base-coin quantity to exchange order ``amount``.

Public API always uses base coin (0.1 = 0.1 BTC). Exchange quirks:

- Deribit inverse perps/futures: API amount is USD notional, multiple of
  ``contract_size`` (BTC $10, ETH $1).
- Deribit linear / options / Coincall: amount is already in base / contracts.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Optional

from cryoexecute.instruments import is_deribit_inverse, normalize_symbol


def snap_to_multiple(value: float, step: float) -> float:
    """Round ``value`` to the nearest positive multiple of ``step`` (half up)."""
    if step <= 0:
        raise ValueError(f"step must be > 0, got {step}")
    if value <= 0:
        raise ValueError(f"value must be > 0, got {value}")
    # Half-up (avoid banker's rounding on *.5)
    n = max(1, int(math.floor(value / step + 0.5)))
    snapped = n * step
    if step >= 1:
        return float(int(round(snapped)))
    decimals = max(0, int(round(-math.log10(step)))) if step < 1 else 0
    return round(snapped, decimals + 2)


def deribit_inverse_amount(
    qty_base: float,
    mark_price: float,
    contract_size: float = 10.0,
) -> float:
    """
    Convert base-coin size to Deribit inverse USD ``amount``.

    ``amount = round(qty_base * mark_price / contract_size) * contract_size``
    """
    if qty_base <= 0:
        raise ValueError("qty_base must be > 0")
    if mark_price <= 0:
        raise ValueError("mark_price must be > 0")
    if contract_size <= 0:
        raise ValueError("contract_size must be > 0")
    raw = qty_base * mark_price
    return snap_to_multiple(raw, contract_size)


def to_exchange_amount(
    qty_base: float,
    symbol: str,
    exchange: str,
    mark_price: Optional[float] = None,
    contract_size: Optional[float] = None,
    instrument_meta: Optional[Dict[str, Any]] = None,
) -> float:
    """
    Map public base-coin ``qty_base`` to the numeric amount the venue expects.

    For Deribit inverse instruments, ``mark_price`` (or ``instrument_meta``)
    is required. Other instruments return ``qty_base`` (caller may still
    snap lot size in the adapter).
    """
    if qty_base <= 0:
        raise ValueError("qty must be > 0")

    symbol = normalize_symbol(symbol, exchange=exchange)
    meta = instrument_meta or {}

    if exchange == "deribit" and is_deribit_inverse(symbol):
        mark = mark_price if mark_price is not None else meta.get("mark_price")
        if mark is None:
            mark = meta.get("markPrice")
        size = contract_size if contract_size is not None else meta.get("contract_size")
        if size is None:
            size = 10.0 if symbol.startswith("BTC") else 1.0
        if mark is None or float(mark) <= 0:
            raise ValueError(
                f"mark_price required to size Deribit inverse {symbol}"
            )
        return deribit_inverse_amount(
            qty_base, float(mark), contract_size=float(size)
        )

    return float(qty_base)


def exchange_amount_to_base(
    amount: float,
    symbol: str,
    exchange: str,
    mark_price: Optional[float] = None,
    contract_size: Optional[float] = None,
) -> float:
    """
    Approximate base-coin size from an exchange fill amount.

    Useful for asserting live fills on inverse Deribit (USD → BTC).
    """
    symbol = normalize_symbol(symbol, exchange=exchange)
    if exchange == "deribit" and is_deribit_inverse(symbol):
        if mark_price is None or mark_price <= 0:
            raise ValueError("mark_price required to convert inverse amount to base")
        size = contract_size if contract_size is not None else (
            10.0 if symbol.startswith("BTC") else 1.0
        )
        # amount is USD notional; base ≈ USD / mark
        return float(amount) / float(mark_price)
    return float(amount)

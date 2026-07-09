"""Public result type returned by DeribitExecutor / CoincallExecutor buy() / sell()."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class ExecutionResult:
    """
    Outcome of a single-leg option execution.

    Deribit fills populate ``avg_price_btc`` (backward compatible since 0.1.0).
    Since 0.2.0, use ``avg_price`` + ``price_currency`` for exchange-agnostic code.
    """

    status: str              # "filled" | "failed" | "partial" | "refused"
    symbol: str
    side: str                # "buy" | "sell"
    requested_qty: float
    filled_qty: float
    avg_price_btc: Optional[float]
    fee_btc: Optional[float]
    order_id: Optional[str]
    phases_total: int
    elapsed_sec: float
    error: Optional[str] = None
    # Since 0.2.0 — native exchange denomination
    avg_price: Optional[float] = None
    price_currency: str = "BTC"
    fee: Optional[float] = None
    fee_currency: Optional[str] = None

    @property
    def success(self) -> bool:
        return self.status == "filled"

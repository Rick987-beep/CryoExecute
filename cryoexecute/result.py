"""Public result type returned by DeribitExecutor.buy() / .sell()."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class ExecutionResult:
    """
    Outcome of a single-leg Deribit option execution.

    All prices and fees are in BTC (Deribit native denomination for options).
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

    @property
    def success(self) -> bool:
        return self.status == "filled"

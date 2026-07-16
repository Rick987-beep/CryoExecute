"""
Deribit Executor Adapter

Implements ExchangeExecutor for Deribit via REST JSON-RPC.

Supports options (BTC premium), inverse futures/perps (USD amount), and
linear USDC futures/perps (base-coin amount).

Key differences from Coincall:
  - Separate /private/buy and /private/sell endpoints (no side parameter)
  - String order states ("open", "filled", "cancelled", "rejected")
  - ``label`` field replaces ``clientOrderId`` (max 64 chars)
  - ``order_id`` does NOT change on edit (replaced=true)

Response normalization for order_manager:
  get_order_status() returns a dict with keys: state, fillQty, avgPrice, orderId
  matching what the order_manager already reads.
"""

from __future__ import annotations

import logging
import math
from typing import Optional

from cryoexecute.exchanges.base import ExchangeExecutor
from cryoexecute.instruments import (
    KIND_OPTION,
    detect_kind,
    is_deribit_inverse,
)

logger = logging.getLogger(__name__)


def _snap_option_price(price: float) -> float:
    """Snap a BTC option premium to Deribit tick size."""
    if price <= 0:
        return price
    tick = 0.0005 if price >= 0.005 else 0.0001
    snapped = round(math.floor(price / tick) * tick, 4)
    return max(snapped, tick)


def _snap_option_qty(qty: float) -> float:
    """Snap option quantity to Deribit's 0.1 contract lot."""
    return round(round(qty / 0.1) * 0.1, 1)


def _snap_to_step(value: float, step: float) -> float:
    if step <= 0 or value <= 0:
        return value
    n = max(1, int(math.floor(value / step + 0.5)))
    snapped = n * step
    if step >= 1:
        return float(int(round(snapped)))
    decimals = max(0, min(8, int(round(-math.log10(step))) + 2))
    return round(snapped, decimals)


def _default_contract_size(symbol: str) -> float:
    if symbol.upper().startswith("ETH"):
        return 1.0
    return 10.0


def _default_future_tick(symbol: str) -> float:
    s = symbol.upper()
    if "ETH" in s and "PERPETUAL" in s:
        return 0.05
    if "PERPETUAL" in s:
        return 0.5
    if s.startswith("ETH"):
        return 0.25
    return 2.5


class DeribitExecutorAdapter(ExchangeExecutor):
    """Order placement, cancellation, and status for Deribit."""

    def __init__(self, auth, market_data=None):
        self._auth = auth
        self._market_data = market_data

    def place_order(
        self,
        symbol: str,
        qty: float,
        side: str,
        order_type: int = 1,
        price: float = None,
        client_order_id: str = None,
        reduce_only: bool = False,
    ) -> Optional[dict]:
        """
        Place an order on Deribit.

        Args:
            symbol: Instrument name
            qty: Exchange amount (USD for inverse futures; contracts/base otherwise)
            side: "buy" or "sell"
            order_type: 1=limit, 2=market
            price: Limit price (BTC for options, USD for inverse futures)
            client_order_id: Maps to Deribit ``label`` (max 64 chars)
            reduce_only: Whether this is a reduce-only order
        """
        method = "private/buy" if side == "buy" else "private/sell"
        kind = detect_kind(symbol, exchange="deribit")
        amount = self._snap_amount(symbol, qty, kind)

        params = {
            "instrument_name": symbol,
            "amount": amount,
            "type": "market" if order_type == 2 else "limit",
        }

        if order_type != 2 and price is not None:
            params["price"] = self._snap_price(symbol, float(price), kind)

        if client_order_id:
            params["label"] = client_order_id[:64]

        if reduce_only:
            params["reduce_only"] = True

        resp = self._auth.call(method, params)

        if not self._auth.is_successful(resp):
            error = resp.get("error", {})
            logger.error(
                "Deribit place_order failed: %s (code=%s, symbol=%s, side=%s, "
                "qty=%s, amount=%s, price=%s)",
                error.get("message", "unknown"),
                error.get("code"),
                symbol,
                side,
                qty,
                amount,
                price,
            )
            return None

        result = resp["result"]
        order = result.get("order", {})

        logger.info(
            "Deribit order placed: %s %s %s %s @ %s state=%s",
            order.get("order_id"),
            side,
            amount,
            symbol,
            order.get("price"),
            order.get("order_state"),
        )

        return {
            "orderId": str(order.get("order_id", "")),
            "clientOrderId": order.get("label", ""),
            "state": order.get("order_state", ""),
            "fillQty": float(order.get("filled_amount", 0)),
            "avgPrice": float(order.get("average_price", 0)),
            "symbol": order.get("instrument_name", symbol),
            "side": side,
            "qty": float(order.get("amount", amount)),
            "price": float(order.get("price", 0) or 0),
            "_trades": result.get("trades", []),
        }

    def cancel_order(self, order_id: str) -> bool:
        resp = self._auth.call("private/cancel", {"order_id": order_id})
        if self._auth.is_successful(resp):
            logger.info("Deribit order cancelled: %s", order_id)
            return True
        error = resp.get("error", {})
        logger.warning(
            "Deribit cancel failed for %s: %s (code=%s)",
            order_id,
            error.get("message", "unknown"),
            error.get("code"),
        )
        return False

    def get_order_status(self, order_id: str) -> Optional[dict]:
        resp = self._auth.call("private/get_order_state", {"order_id": order_id})
        if not self._auth.is_successful(resp):
            logger.debug(
                "Deribit get_order_state failed for %s: %s",
                order_id,
                resp.get("error"),
            )
            return None

        o = resp["result"]
        return {
            "orderId": str(o.get("order_id", "")),
            "state": o.get("order_state", ""),
            "fillQty": float(o.get("filled_amount", 0)),
            "avgPrice": float(o.get("average_price", 0)),
            "symbol": o.get("instrument_name", ""),
            "side": o.get("direction", ""),
            "clientOrderId": o.get("label", ""),
            "price": float(o.get("price", 0) or 0),
            "qty": float(o.get("amount", 0)),
            "_replaced": o.get("replaced", False),
            "_order_type": o.get("order_type", ""),
            "_cancel_reason": o.get("cancel_reason", ""),
        }

    def close_position(self, symbol: str, order_type: str = "market") -> Optional[dict]:
        """Close entire position via ``private/close_position``."""
        params = {"instrument_name": symbol, "type": order_type}
        resp = self._auth.call("private/close_position", params)
        if not self._auth.is_successful(resp):
            error = resp.get("error", {})
            logger.error(
                "Deribit close_position failed for %s: %s",
                symbol,
                error.get("message", error),
            )
            return None
        result = resp.get("result") or {}
        order = result.get("order") or result
        return {
            "orderId": str(order.get("order_id", "")),
            "state": order.get("order_state", ""),
            "fillQty": float(order.get("filled_amount", 0) or 0),
            "avgPrice": float(order.get("average_price", 0) or 0),
            "symbol": symbol,
            "_trades": result.get("trades", []),
            "raw": result,
        }

    def _snap_amount(self, symbol: str, qty: float, kind: str) -> float:
        if kind == KIND_OPTION:
            return _snap_option_qty(qty)
        if is_deribit_inverse(symbol):
            step = self._contract_size(symbol)
            return _snap_to_step(qty, step)
        # linear: snap to min trade amount when known
        min_amt = self._min_trade_amount(symbol) or 0.0001
        return _snap_to_step(qty, min_amt)

    def _snap_price(self, symbol: str, price: float, kind: str) -> float:
        if kind == KIND_OPTION:
            return _snap_option_price(price)
        tick = self._tick_size(symbol) or _default_future_tick(symbol)
        return _snap_to_step(price, tick)

    def _instrument_meta(self, symbol: str) -> dict:
        if self._market_data is not None and hasattr(self._market_data, "get_instrument"):
            meta = self._market_data.get_instrument(symbol)
            if meta:
                return meta
        return {}

    def _contract_size(self, symbol: str) -> float:
        meta = self._instrument_meta(symbol)
        size = meta.get("contract_size")
        if size:
            return float(size)
        return _default_contract_size(symbol)

    def _tick_size(self, symbol: str) -> Optional[float]:
        meta = self._instrument_meta(symbol)
        tick = meta.get("tick_size")
        return float(tick) if tick else None

    def _min_trade_amount(self, symbol: str) -> Optional[float]:
        meta = self._instrument_meta(symbol)
        amt = meta.get("min_trade_amount")
        return float(amt) if amt else None

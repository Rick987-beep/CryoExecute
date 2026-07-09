"""
Coincall Executor Adapter

Limit orders on Coincall options. Prices are USD premiums per contract.
Minimum lot size is 0.01 contracts. Order states are int codes (see COINCALL_STATE_MAP).
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from cryoexecute.exchanges.base import ExchangeExecutor

logger = logging.getLogger(__name__)


def _snap_qty(qty: float) -> float:
    """Snap quantity to Coincall minimum lot (0.01 contracts)."""
    return round(round(qty / 0.01) * 0.01, 2)


def _snap_price(price: float) -> float:
    """Round USD limit price to two decimal places."""
    return round(price, 2)


def _side_to_int(side: str) -> int:
    return 1 if side == "buy" else 2


class CoincallExecutorAdapter(ExchangeExecutor):
    """Order placement, cancellation, and status for Coincall."""

    def __init__(self, auth):
        self._auth = auth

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
        payload: dict = {
            "symbol": symbol,
            "qty": _snap_qty(qty),
            "tradeSide": _side_to_int(side),
            "tradeType": order_type,
        }
        if price is not None:
            payload["price"] = _snap_price(price)
        if reduce_only:
            payload["reduceOnly"] = 1
        if client_order_id:
            payload["clientOrderId"] = int(client_order_id)

        response = self._auth.post("/open/option/order/create/v1", payload)
        if not self._auth.is_successful(response):
            logger.error(
                "Coincall place_order failed for %s: %s",
                symbol,
                response.get("msg"),
            )
            return None

        order_id = response.get("data")
        logger.info("Coincall order placed: %s for %s", order_id, symbol)
        return {
            "orderId": str(order_id),
            "state": 0,
            "fillQty": 0.0,
            "avgPrice": 0.0,
            "symbol": symbol,
            "side": side,
        }

    def cancel_order(self, order_id: str) -> bool:
        response = self._auth.post(
            "/open/option/order/cancel/v1",
            {"orderId": int(order_id)},
        )
        if self._auth.is_successful(response):
            logger.info("Coincall order cancelled: %s", order_id)
            return True
        logger.error(
            "Failed to cancel order %s: %s",
            order_id,
            response.get("msg"),
        )
        return False

    def get_order_status(self, order_id: str) -> Optional[dict]:
        response = self._auth.get(
            f"/open/option/order/singleQuery/v1?orderId={order_id}"
        )
        if not self._auth.is_successful(response):
            logger.debug(
                "Coincall get_order_status failed for %s: %s",
                order_id,
                response.get("msg"),
            )
            return None

        data = response.get("data", {})
        return {
            "orderId": str(data.get("orderId", order_id)),
            "state": data.get("state"),
            "fillQty": float(data.get("fillQty", 0)),
            "avgPrice": float(data.get("avgPrice", 0) or 0),
            "symbol": data.get("symbol", ""),
            "side": data.get("tradeSide"),
            "clientOrderId": data.get("clientOrderId"),
            "price": float(data.get("price", 0) or 0),
            "qty": float(data.get("qty", 0) or 0),
        }

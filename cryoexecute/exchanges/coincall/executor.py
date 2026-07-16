"""
Coincall Executor Adapter

Routes options to ``/open/option/order/...`` and linear perps to
``/open/futures/order/...``. Quantities are in contracts (options) or
base coin (perps). Prices are USD.
"""

from __future__ import annotations

import logging
from typing import Dict, Optional

from cryoexecute.exchanges.base import ExchangeExecutor
from cryoexecute.instruments import KIND_OPTION, detect_kind, normalize_symbol

logger = logging.getLogger(__name__)


def _snap_option_qty(qty: float) -> float:
    return round(round(qty / 0.01) * 0.01, 2)


def _snap_futures_qty(qty: float, symbol: str) -> float:
    # BTC min 0.001, ETH min 0.01
    step = 0.01 if symbol.upper().startswith("ETH") else 0.001
    n = max(1, int(round(qty / step)))
    return round(n * step, 6)


def _snap_option_price(price: float) -> float:
    return round(price, 2)


def _snap_futures_price(price: float, symbol: str) -> float:
    # BTC tick 0.1, ETH tick 0.01
    tick = 0.01 if symbol.upper().startswith("ETH") else 0.1
    n = int(round(price / tick))
    return round(n * tick, 4)


def _side_to_int(side: str) -> int:
    return 1 if side == "buy" else 2


class CoincallExecutorAdapter(ExchangeExecutor):
    """Order placement, cancellation, and status for Coincall options + perps."""

    def __init__(self, auth):
        self._auth = auth
        # order_id → "option" | "futures" for cancel/status routing
        self._order_routes: Dict[str, str] = {}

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
        symbol = normalize_symbol(symbol, exchange="coincall")
        kind = detect_kind(symbol, exchange="coincall")
        is_futures = kind != KIND_OPTION

        if is_futures:
            snapped_qty = _snap_futures_qty(qty, symbol)
            path = "/open/futures/order/create/v1"
            route = "futures"
        else:
            snapped_qty = _snap_option_qty(qty)
            path = "/open/option/order/create/v1"
            route = "option"

        payload: dict = {
            "symbol": symbol,
            "qty": snapped_qty,
            "tradeSide": _side_to_int(side),
            "tradeType": order_type,
        }
        if price is not None:
            payload["price"] = (
                _snap_futures_price(price, symbol)
                if is_futures
                else _snap_option_price(price)
            )
        if reduce_only:
            payload["reduceOnly"] = 1
        if client_order_id:
            payload["clientOrderId"] = int(client_order_id)

        response = self._auth.post(path, payload)
        if not self._auth.is_successful(response):
            logger.error(
                "Coincall place_order failed for %s via %s: %s",
                symbol,
                path,
                response.get("msg"),
            )
            return None

        order_id = response.get("data")
        order_id_str = str(order_id)
        self._order_routes[order_id_str] = route
        logger.info(
            "Coincall %s order placed: %s for %s", route, order_id, symbol
        )
        return {
            "orderId": order_id_str,
            "state": 0,
            "fillQty": 0.0,
            "avgPrice": 0.0,
            "symbol": symbol,
            "side": side,
            "_route": route,
        }

    def cancel_order(self, order_id: str) -> bool:
        route = self._order_routes.get(str(order_id), "option")
        paths = (
            ["/open/futures/order/cancel/v1", "/open/option/order/cancel/v1"]
            if route == "futures"
            else ["/open/option/order/cancel/v1", "/open/futures/order/cancel/v1"]
        )
        for path in paths:
            response = self._auth.post(path, {"orderId": int(order_id)})
            if self._auth.is_successful(response):
                logger.info("Coincall order cancelled: %s via %s", order_id, path)
                return True
        logger.error("Failed to cancel order %s on both option and futures paths", order_id)
        return False

    def get_order_status(self, order_id: str) -> Optional[dict]:
        route = self._order_routes.get(str(order_id), "option")
        paths = (
            [
                f"/open/futures/order/singleQuery/v1?orderId={order_id}",
                f"/open/option/order/singleQuery/v1?orderId={order_id}",
            ]
            if route == "futures"
            else [
                f"/open/option/order/singleQuery/v1?orderId={order_id}",
                f"/open/futures/order/singleQuery/v1?orderId={order_id}",
            ]
        )
        for path in paths:
            response = self._auth.get(path)
            if self._auth.is_successful(response):
                data = response.get("data", {}) or {}
                return {
                    "orderId": str(data.get("orderId", order_id)),
                    "state": data.get("state"),
                    "fillQty": float(data.get("fillQty", 0) or 0),
                    "avgPrice": float(data.get("avgPrice", 0) or 0),
                    "symbol": data.get("symbol", ""),
                    "side": data.get("tradeSide"),
                    "clientOrderId": data.get("clientOrderId"),
                    "price": float(data.get("price", 0) or 0),
                    "qty": float(data.get("qty", 0) or 0),
                }
        logger.debug("Coincall get_order_status failed for %s", order_id)
        return None

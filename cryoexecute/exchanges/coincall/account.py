"""
Coincall account / position adapter (futures + options).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from cryoexecute.exchanges.base import ExchangeAccountManager

logger = logging.getLogger(__name__)


class CoincallAccountManager(ExchangeAccountManager):
    def __init__(self, auth):
        self._auth = auth

    def get_account_info(self, force_refresh: bool = False) -> Optional[dict]:
        # Best-effort: futures account endpoint varies; return raw if present.
        response = self._auth.get("/open/account/v1")
        if self._auth.is_successful(response):
            return response.get("data")
        return None

    def get_positions(self, force_refresh: bool = False) -> list:
        positions: List[Dict[str, Any]] = []
        response = self._auth.get("/open/futures/position/get/v1")
        if self._auth.is_successful(response):
            data = response.get("data") or []
            if isinstance(data, dict):
                data = data.get("list") or data.get("positions") or [data]
            for p in data:
                if not isinstance(p, dict):
                    continue
                qty = float(p.get("qty") or p.get("positionQty") or p.get("size") or 0)
                if qty == 0:
                    continue
                symbol = p.get("symbol") or p.get("symbolName") or ""
                positions.append({
                    "symbol": symbol,
                    "instrument_name": symbol,
                    "size": qty,
                    "size_currency": qty,
                    "direction": p.get("side") or p.get("tradeSide") or (
                        "buy" if qty > 0 else "sell"
                    ),
                    "average_price": float(p.get("avgPrice") or p.get("entryPrice") or 0),
                    "mark_price": float(p.get("markPrice") or 0),
                    "kind": "future",
                    "raw": p,
                })
        return positions

    def get_open_orders(self, force_refresh: bool = False) -> list:
        response = self._auth.get("/open/futures/order/pending/v1")
        if not self._auth.is_successful(response):
            return []
        data = response.get("data") or []
        if isinstance(data, dict):
            data = data.get("list") or []
        return list(data)

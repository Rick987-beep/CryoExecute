"""
Deribit account / position adapter.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from cryoexecute.exchanges.base import ExchangeAccountManager

logger = logging.getLogger(__name__)


class DeribitAccountManager(ExchangeAccountManager):
    """Account summary and positions via Deribit private REST."""

    def __init__(self, auth):
        self._auth = auth

    def get_account_info(self, force_refresh: bool = False) -> Optional[dict]:
        resp = self._auth.call(
            "private/get_account_summary",
            {"currency": "BTC", "extended": True},
        )
        if not self._auth.is_successful(resp):
            logger.warning("Deribit get_account_summary failed: %s", resp.get("error"))
            return None
        return resp.get("result")

    def get_positions(self, force_refresh: bool = False) -> list:
        """Return normalized open positions (size != 0)."""
        positions: List[Dict[str, Any]] = []
        for currency in ("BTC", "ETH", "USDC"):
            resp = self._auth.call(
                "private/get_positions",
                {"currency": currency},
            )
            if not self._auth.is_successful(resp):
                continue
            for p in resp.get("result") or []:
                size = float(p.get("size") or 0)
                if size == 0:
                    continue
                positions.append(self._normalize_position(p))
        return positions

    def get_open_orders(self, force_refresh: bool = False) -> list:
        resp = self._auth.call("private/get_open_orders", {"currency": "BTC"})
        if not self._auth.is_successful(resp):
            return []
        return list(resp.get("result") or [])

    def get_position(self, symbol: str) -> Optional[dict]:
        resp = self._auth.call(
            "private/get_position",
            {"instrument_name": symbol},
        )
        if not self._auth.is_successful(resp):
            logger.debug(
                "Deribit get_position failed for %s: %s",
                symbol,
                resp.get("error"),
            )
            return None
        p = resp.get("result") or {}
        size = float(p.get("size") or 0)
        if size == 0:
            return None
        return self._normalize_position(p)

    @staticmethod
    def _normalize_position(p: dict) -> dict:
        size = float(p.get("size") or 0)
        size_currency = p.get("size_currency")
        if size_currency is not None:
            size_currency = float(size_currency)
        direction = p.get("direction") or ("buy" if size > 0 else "sell")
        return {
            "symbol": p.get("instrument_name", ""),
            "instrument_name": p.get("instrument_name", ""),
            "size": size,
            "size_currency": size_currency,
            "direction": direction,
            "average_price": float(p.get("average_price") or 0),
            "mark_price": float(p.get("mark_price") or 0),
            "kind": p.get("kind"),
            "raw": p,
        }

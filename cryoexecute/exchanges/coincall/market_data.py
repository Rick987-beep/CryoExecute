"""
Coincall Market Data Adapter

USD-denominated option quotes. Orderbooks are tagged ``_currency: "USD"``
so FillManager and PricingEngine use the correct denomination.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

from cryoexecute.exchanges.base import ExchangeMarketData

logger = logging.getLogger(__name__)


class TTLCache:
    """Simple dict-based cache with time-to-live and max size."""

    def __init__(self, ttl_seconds: int = 30, max_size: int = 100):
        self.ttl_seconds = ttl_seconds
        self.max_size = max_size
        self._cache: Dict[str, Tuple[Any, float]] = {}

    def get(self, key: str) -> Optional[Any]:
        if key not in self._cache:
            return None
        value, timestamp = self._cache[key]
        if time.time() - timestamp > self.ttl_seconds:
            del self._cache[key]
            return None
        return value

    def set(self, key: str, value: Any) -> None:
        if len(self._cache) >= self.max_size:
            oldest_key = min(self._cache.keys(), key=lambda k: self._cache[k][1])
            del self._cache[oldest_key]
        self._cache[key] = (value, time.time())

    def fresh_items(self):
        now = time.time()
        expired = []
        for key, (value, ts) in list(self._cache.items()):
            if now - ts > self.ttl_seconds:
                expired.append(key)
            else:
                yield key, value
        for key in expired:
            del self._cache[key]


class CoincallMarketDataAdapter(ExchangeMarketData):
    """Coincall option market data with USD-native orderbook prices."""

    def __init__(self, auth):
        self._auth = auth
        self._index_cache: Optional[float] = None
        self._index_cache_time: float = 0.0
        self._instruments_cache = TTLCache(ttl_seconds=30, max_size=10)
        self._details_cache = TTLCache(ttl_seconds=30, max_size=200)

    def get_index_price(self, underlying: str = "BTC", use_cache: bool = True) -> Optional[float]:
        if use_cache and self._index_cache is not None:
            if time.time() - self._index_cache_time < 30:
                return self._index_cache

        for _key, details in self._details_cache.fresh_items():
            if isinstance(details, dict) and "indexPrice" in details:
                price = float(details["indexPrice"])
                if price > 0:
                    self._update_index_cache(price)
                    return price

        try:
            instruments = self.get_option_instruments(underlying)
            if instruments:
                symbol = instruments[0].get("symbolName")
                if symbol:
                    details = self.get_option_details(symbol)
                    if details and "indexPrice" in details:
                        price = float(details["indexPrice"])
                        if price > 0:
                            self._update_index_cache(price)
                            return price
        except Exception as e:
            logger.warning("BTC index from option detail failed: %s", e)

        try:
            response = requests.get(
                "https://fapi.binance.com/fapi/v1/ticker/price?symbol=BTCUSDT",
                timeout=5,
            )
            if response.status_code == 200:
                data = response.json()
                price = float(data.get("price", 0))
                if price > 0:
                    self._update_index_cache(price)
                    return price
        except Exception as e:
            logger.warning("Binance fallback for index price failed: %s", e)

        return self._index_cache

    def _update_index_cache(self, price: float) -> None:
        self._index_cache = price
        self._index_cache_time = time.time()
        logger.debug("BTC index price: $%s", f"{price:,.2f}")

    def get_option_instruments(self, underlying: str = "BTC") -> Optional[List[Dict[str, Any]]]:
        cache_key = f"instruments_{underlying}"
        cached = self._instruments_cache.get(cache_key)
        if cached is not None:
            return cached

        endpoint = f"/open/option/getInstruments/{underlying}"
        try:
            url = f"{self._auth.base_url}{endpoint}"
            response = requests.get(url, timeout=10)
            if response.status_code == 200:
                data = response.json()
                if data.get("code") == 0 and data.get("data"):
                    instruments = data["data"]
                    if isinstance(instruments, list) and instruments:
                        self._instruments_cache.set(cache_key, instruments)
                        return instruments
        except Exception as e:
            logger.debug("Public instruments fetch failed: %s", e)

        response = self._auth.get(endpoint)
        if self._auth.is_successful(response):
            data = response.get("data", [])
            if isinstance(data, list) and data:
                self._instruments_cache.set(cache_key, data)
                return data

        logger.error("Failed to get option instruments for %s", underlying)
        return None

    def get_option_details(self, symbol: str) -> Optional[Dict[str, Any]]:
        cached = self._details_cache.get(symbol)
        if cached is not None:
            return cached

        response = self._auth.get(f"/open/option/detail/v1/{symbol}")
        if self._auth.is_successful(response):
            details = response.get("data", {})
            self._details_cache.set(symbol, details)
            return details

        try:
            url = f"{self._auth.base_url}/open/option/detail/v1/{symbol}"
            response = requests.get(url, timeout=10)
            if response.status_code == 200:
                data = response.json()
                if data.get("code") == 0 and data.get("data"):
                    details = data["data"]
                    self._details_cache.set(symbol, details)
                    return details
        except Exception as e:
            logger.error("Error getting option details for %s: %s", symbol, e)

        return None

    def get_option_orderbook(self, symbol: str) -> Optional[Dict[str, Any]]:
        response = self._auth.get(f"/open/option/order/orderbook/v1/{symbol}")
        if not self._auth.is_successful(response):
            logger.error(
                "Failed to get orderbook for %s: %s",
                symbol,
                response.get("msg"),
            )
            return None

        depth = response.get("data", {})
        if not depth.get("mark"):
            details = self.get_option_details(symbol)
            if details:
                mark = details.get("markPrice", 0)
                if mark:
                    depth["mark"] = float(mark)
        # USD denomination — required by FillManager._build_snapshot()
        depth["_currency"] = "USD"
        return depth

    def get_orderbook(self, symbol: str) -> Optional[Dict[str, Any]]:
        from cryoexecute.instruments import KIND_OPTION, detect_kind, normalize_symbol

        symbol = normalize_symbol(symbol, exchange="coincall")
        try:
            kind = detect_kind(symbol, exchange="coincall")
        except ValueError:
            kind = KIND_OPTION

        if kind == KIND_OPTION:
            return self.get_option_orderbook(symbol)
        return self._futures_orderbook(symbol)

    def _futures_orderbook(self, symbol: str) -> Optional[Dict[str, Any]]:
        # Docs show both BTCUSD and BTC-USD; try API symbol first.
        for query_symbol in (symbol, symbol.replace("USD", "-USD") if "USD" in symbol else symbol):
            response = self._auth.get(
                f"/open/futures/market/orderbook?symbol={query_symbol}&depth=10"
            )
            if not self._auth.is_successful(response):
                continue
            data = response.get("data") or {}
            bids_raw = data.get("bids") or []
            asks_raw = data.get("asks") or []

            def to_dicts(levels):
                out = []
                for level in levels:
                    if isinstance(level, (list, tuple)) and len(level) >= 2:
                        out.append({"price": float(level[0]), "qty": float(level[1])})
                    elif isinstance(level, dict):
                        out.append({
                            "price": float(level.get("price", 0)),
                            "qty": float(level.get("qty") or level.get("size") or 0),
                        })
                return out

            bids = to_dicts(bids_raw)
            asks = to_dicts(asks_raw)
            mark = 0.0
            if bids and asks:
                mark = (bids[0]["price"] + asks[0]["price"]) / 2.0
            elif bids:
                mark = bids[0]["price"]
            elif asks:
                mark = asks[0]["price"]

            return {
                "bids": bids,
                "asks": asks,
                "mark": mark,
                "_currency": "USD",
                "_index_price": mark,
            }
        logger.error("Failed to get Coincall futures orderbook for %s", symbol)
        return None

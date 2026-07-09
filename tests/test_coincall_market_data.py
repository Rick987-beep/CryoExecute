"""Tests for Coincall market data adapter."""

from unittest.mock import MagicMock

from cryoexecute.exchanges.coincall.market_data import CoincallMarketDataAdapter


def test_orderbook_tagged_usd():
    auth = MagicMock()
    auth.get.return_value = {
        "code": 0,
        "data": {
            "bids": [{"price": 50.0, "qty": 1}],
            "asks": [{"price": 55.0, "qty": 1}],
        },
    }
    auth.is_successful.return_value = True
    md = CoincallMarketDataAdapter(auth)
    md.get_option_details = MagicMock(return_value={"markPrice": 52.5})
    ob = md.get_option_orderbook("BTCUSD-28MAR26-100000-C")
    assert ob["_currency"] == "USD"
    assert ob["mark"] == 52.5

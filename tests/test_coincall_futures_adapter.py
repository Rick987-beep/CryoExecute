"""Unit tests for Coincall futures vs option routing."""

from unittest.mock import MagicMock

from cryoexecute.exchanges.coincall.executor import CoincallExecutorAdapter


def test_option_routes_to_option_endpoint():
    auth = MagicMock()
    auth.is_successful.return_value = True
    auth.post.return_value = {"code": 0, "data": 111}
    adapter = CoincallExecutorAdapter(auth)
    adapter.place_order(
        symbol="BTCUSD-28MAR26-100000-C",
        qty=0.01,
        side="buy",
        order_type=1,
        price=100.0,
    )
    path = auth.post.call_args[0][0]
    assert path == "/open/option/order/create/v1"


def test_perp_routes_to_futures_endpoint():
    auth = MagicMock()
    auth.is_successful.return_value = True
    auth.post.return_value = {"code": 0, "data": 222}
    adapter = CoincallExecutorAdapter(auth)
    result = adapter.place_order(
        symbol="BTC-PERP",
        qty=0.1,
        side="buy",
        order_type=2,
    )
    path, payload = auth.post.call_args[0]
    assert path == "/open/futures/order/create/v1"
    assert payload["symbol"] == "BTCUSD"
    assert payload["tradeType"] == 2
    assert payload["qty"] == 0.1
    assert result["_route"] == "futures"


def test_futures_qty_snap_btc():
    auth = MagicMock()
    auth.is_successful.return_value = True
    auth.post.return_value = {"code": 0, "data": 333}
    adapter = CoincallExecutorAdapter(auth)
    adapter.place_order(
        symbol="BTCUSD",
        qty=0.0014,
        side="sell",
        order_type=1,
        price=64000.15,
    )
    _path, payload = auth.post.call_args[0]
    assert payload["qty"] == 0.001
    assert payload["price"] == 64000.2

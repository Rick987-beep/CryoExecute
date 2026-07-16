"""Tests for Coincall executor adapter."""

from unittest.mock import MagicMock

from cryoexecute.exchanges.coincall.executor import (
    CoincallExecutorAdapter,
    _side_to_int,
    _snap_option_price,
    _snap_option_qty,
)


def test_snap_qty_minimum_lot():
    assert _snap_option_qty(0.011) == 0.01
    assert _snap_option_qty(0.06) == 0.06


def test_snap_price_two_decimals():
    assert _snap_option_price(12.3456) == 12.35


def test_side_to_int():
    assert _side_to_int("buy") == 1
    assert _side_to_int("sell") == 2


def test_place_order_sends_usd_price_and_snapped_qty():
    auth = MagicMock()
    auth.post.return_value = {"code": 0, "data": 12345}
    auth.is_successful.return_value = True
    adapter = CoincallExecutorAdapter(auth)

    result = adapter.place_order(
        symbol="BTCUSD-28MAR26-100000-C",
        qty=0.011,
        side="buy",
        price=12.345,
    )
    assert result is not None
    assert result["orderId"] == "12345"
    path = auth.post.call_args[0][0]
    payload = auth.post.call_args[0][1]
    assert path == "/open/option/order/create/v1"
    assert payload["qty"] == 0.01
    assert payload["price"] == 12.35
    assert payload["tradeSide"] == 1


def test_get_order_status_normalizes_fields():
    auth = MagicMock()
    auth.get.return_value = {
        "code": 0,
        "data": {
            "orderId": 99,
            "state": 0,
            "fillQty": 0,
            "avgPrice": 0,
            "symbol": "BTCUSD-28MAR26-100000-C",
        },
    }
    auth.is_successful.return_value = True
    adapter = CoincallExecutorAdapter(auth)
    status = adapter.get_order_status("99")
    assert status["orderId"] == "99"
    assert status["state"] == 0
    assert status["fillQty"] == 0.0

"""Unit tests for Deribit futures-aware executor adapter."""

from unittest.mock import MagicMock

import pytest

from cryoexecute.exchanges.deribit.executor import DeribitExecutorAdapter


def test_market_order_inverse_uses_usd_amount_not_option_lot():
    auth = MagicMock()
    auth.is_successful.return_value = True
    auth.call.return_value = {
        "result": {
            "order": {
                "order_id": "1",
                "order_state": "filled",
                "filled_amount": 6400,
                "average_price": 64000,
                "amount": 6400,
                "price": 0,
                "instrument_name": "BTC-PERPETUAL",
                "label": "",
            },
            "trades": [],
        }
    }
    adapter = DeribitExecutorAdapter(auth)
    result = adapter.place_order(
        symbol="BTC-PERPETUAL",
        qty=6400,
        side="buy",
        order_type=2,
    )
    assert result["orderId"] == "1"
    method, params = auth.call.call_args[0]
    assert method == "private/buy"
    assert params["type"] == "market"
    assert params["amount"] == 6400
    assert "price" not in params


def test_limit_option_still_snaps_btc_tick():
    auth = MagicMock()
    auth.is_successful.return_value = True
    auth.call.return_value = {
        "result": {
            "order": {
                "order_id": "2",
                "order_state": "open",
                "filled_amount": 0,
                "average_price": 0,
                "amount": 0.1,
                "price": 0.0105,
                "instrument_name": "BTC-28MAR26-100000-C",
                "label": "",
            },
            "trades": [],
        }
    }
    adapter = DeribitExecutorAdapter(auth)
    adapter.place_order(
        symbol="BTC-28MAR26-100000-C",
        qty=0.1,
        side="buy",
        order_type=1,
        price=0.01053,
    )
    _method, params = auth.call.call_args[0]
    assert params["type"] == "limit"
    assert params["amount"] == 0.1
    # snapped to 0.0001 tick below 0.005? 0.01053 >= 0.005 → 0.0005 tick
    assert params["price"] == 0.0105


def test_inverse_amount_snaps_to_contract_size():
    auth = MagicMock()
    auth.is_successful.return_value = True
    auth.call.return_value = {
        "result": {
            "order": {
                "order_id": "3",
                "order_state": "open",
                "filled_amount": 0,
                "average_price": 0,
                "amount": 6410,
                "price": 50000,
                "instrument_name": "BTC-PERPETUAL",
                "label": "",
            },
            "trades": [],
        }
    }
    md = MagicMock()
    md.get_instrument.return_value = {
        "contract_size": 10,
        "tick_size": 0.5,
        "min_trade_amount": 10,
    }
    adapter = DeribitExecutorAdapter(auth, market_data=md)
    adapter.place_order(
        symbol="BTC-PERPETUAL",
        qty=6405,
        side="buy",
        order_type=1,
        price=50000.3,
    )
    _method, params = auth.call.call_args[0]
    assert params["amount"] == 6410  # half-up to 10
    assert params["price"] == 50000.5

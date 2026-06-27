"""Tests for FillManager with mocked OrderManager and market data."""

import time
from unittest.mock import MagicMock

import pytest

from cryoexecute.execution.fill_manager import FillManager
from cryoexecute.execution.fill_result import FillStatus
from cryoexecute.execution.profiles import ExecutionProfile, PhaseConfig
from cryoexecute.order_manager import OrderPurpose, OrderRecord, OrderStatus


def _make_md(books=None):
    md = MagicMock()
    default_book = {
        "bids": [{"price": 0.0100, "qty": 1.0}],
        "asks": [{"price": 0.0110, "qty": 1.0}],
        "mark": 525.0,
        "_mark_btc": 0.0105,
        "_index_price": 50000.0,
        "_currency": "BTC",
    }
    _books = books or {}

    def get_ob(symbol):
        return _books.get(symbol, default_book)

    md.get_option_orderbook = MagicMock(side_effect=get_ob)
    return md


def _make_om():
    om = MagicMock()
    om._orders = {}
    counter = [0]

    def place_order(lifecycle_id, leg_index, purpose, symbol, side, qty, price, reduce_only=False):
        counter[0] += 1
        oid = f"ORD-{counter[0]}"
        rec = OrderRecord(
            order_id=oid,
            lifecycle_id=lifecycle_id,
            leg_index=leg_index,
            purpose=purpose,
            symbol=symbol,
            side=side,
            qty=qty,
            price=price,
            reduce_only=reduce_only,
            status=OrderStatus.LIVE,
            placed_at=time.time(),
        )
        om._orders[oid] = rec
        return rec

    def poll_order(order_id):
        return om._orders.get(order_id)

    om.place_order = MagicMock(side_effect=place_order)
    om.poll_order = MagicMock(side_effect=poll_order)
    om.requote_order = MagicMock(return_value=None)
    om.cancel_order = MagicMock(return_value=True)
    return om


def test_place_single_leg_pending():
    om, md = _make_om(), _make_md()
    profile = ExecutionProfile(
        name="test",
        open_phases=[PhaseConfig(pricing="aggressive", duration_seconds=60)],
    )
    mgr = FillManager(om, md, profile=profile, direction="open")
    legs = [{"symbol": "BTC-1JAN26-100000-C", "qty": 0.1, "side": "buy"}]

    result = mgr.place_all(legs, lifecycle_id="T1", purpose=OrderPurpose.OPEN_LEG)

    assert result.status == FillStatus.PENDING
    assert len(result.legs) == 1
    assert result.legs[0].order_id is not None
    om.place_order.assert_called_once()


def test_refused_when_no_orderbook():
    om = _make_om()
    md = MagicMock()
    md.get_option_orderbook = MagicMock(return_value=None)
    profile = ExecutionProfile(
        name="test",
        open_phases=[PhaseConfig(pricing="aggressive")],
    )
    mgr = FillManager(om, md, profile=profile, direction="open")
    legs = [{"symbol": "MISSING", "qty": 0.1, "side": "buy"}]

    result = mgr.place_all(legs, lifecycle_id="T2", purpose=OrderPurpose.OPEN_LEG)

    assert result.status == FillStatus.REFUSED
    om.place_order.assert_not_called()

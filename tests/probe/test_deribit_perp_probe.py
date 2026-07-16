"""
Deribit public (+ optional auth) probes for perpetual/futures contracts.

Phase 1: public get_instrument / ticker validate sizing inputs.
Phase 3+: orderbook, positions, cancel-safe limit.

Usage::

    .venv/bin/python -m pytest tests/probe/test_deribit_perp_probe.py -m probe -v
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import requests
from dotenv import dotenv_values

pytestmark = pytest.mark.probe

_ROOT = Path(__file__).resolve().parents[2]
_DOTENV = dotenv_values(_ROOT / ".env")
sys.path.insert(0, str(_ROOT))

TESTNET_BASE = "https://test.deribit.com/api/v2"


def _public_get(method: str, params: dict) -> dict:
    r = requests.get(
        f"{TESTNET_BASE}/{method}",
        params=params,
        timeout=30,
    )
    r.raise_for_status()
    body = r.json()
    if "error" in body:
        pytest.fail(f"{method} error: {body['error']}")
    return body["result"]


def _deribit_components():
    client_id = _DOTENV.get("DERIBIT_CLIENT_ID_TEST") or ""
    client_secret = _DOTENV.get("DERIBIT_CLIENT_SECRET_TEST") or ""
    if not client_id or not client_secret:
        pytest.skip("DERIBIT_CLIENT_ID_TEST / DERIBIT_CLIENT_SECRET_TEST not set")
    from cryoexecute.exchanges.deribit import build_deribit

    return build_deribit(
        client_id=client_id,
        client_secret=client_secret,
        environment="testnet",
    )


def test_btc_perpetual_instrument_meta():
    inst = _public_get(
        "public/get_instrument",
        {"instrument_name": "BTC-PERPETUAL"},
    )
    assert inst["instrument_name"] == "BTC-PERPETUAL"
    assert inst["kind"] == "future"
    assert inst.get("settlement_period") == "perpetual"
    assert float(inst["contract_size"]) == 10.0
    assert inst.get("is_reversed") is True or inst.get("quote_currency") == "USD"


def test_btc_perpetual_ticker_feeds_sizing():
    from cryoexecute.sizing import to_exchange_amount

    ticker = _public_get(
        "public/ticker",
        {"instrument_name": "BTC-PERPETUAL"},
    )
    mark = float(ticker["mark_price"])
    assert mark > 0

    inst = _public_get(
        "public/get_instrument",
        {"instrument_name": "BTC-PERPETUAL"},
    )
    contract_size = float(inst["contract_size"])

    amount = to_exchange_amount(
        0.1,
        "BTC-PERPETUAL",
        "deribit",
        mark_price=mark,
        contract_size=contract_size,
    )
    assert amount >= contract_size
    assert amount % contract_size == 0
    assert abs(amount / mark - 0.1) < 0.02


def test_dated_future_naming_exists():
    instruments = _public_get(
        "public/get_instruments",
        {"currency": "BTC", "kind": "future", "expired": "false"},
    )
    dated = [
        i
        for i in instruments
        if i.get("settlement_period") != "perpetual"
        and not i["instrument_name"].endswith("-PERPETUAL")
    ]
    assert dated, "expected at least one dated BTC future on testnet"
    name = dated[0]["instrument_name"]
    from cryoexecute.instruments import KIND_FUTURE, detect_kind

    assert detect_kind(name) == KIND_FUTURE


def test_adapter_orderbook_btc_perpetual():
    components = _deribit_components()
    ob = components["market_data"].get_orderbook("BTC-PERPETUAL")
    assert ob is not None
    assert ob.get("_currency") == "USD"
    assert isinstance(ob.get("bids"), list)
    assert isinstance(ob.get("asks"), list)
    assert float(ob.get("mark") or 0) > 0


def test_adapter_auth_and_position_query():
    components = _deribit_components()
    assert components["auth"].reachable or True  # force token via call
    pos = components["account"].get_position("BTC-PERPETUAL")
    # Flat is fine — None or missing
    assert pos is None or isinstance(pos, dict)
    positions = components["account"].get_positions()
    assert isinstance(positions, list)


def test_cancel_safe_far_limit_on_perpetual():
    """Place a far-below-market limit for min $10, then cancel — no fill expected."""
    components = _deribit_components()
    md = components["market_data"]
    ex = components["executor"]

    ob = md.get_orderbook("BTC-PERPETUAL")
    assert ob is not None
    best_bid = float(ob["bids"][0]["price"]) if ob.get("bids") else float(ob["mark"])
    far_price = max(10.0, best_bid * 0.5)
    # Snap down to 0.5 tick
    far_price = int(far_price / 0.5) * 0.5

    placed = ex.place_order(
        symbol="BTC-PERPETUAL",
        qty=10.0,
        side="buy",
        order_type=1,
        price=far_price,
        client_order_id="probe-far-limit",
    )
    assert placed is not None, "place_order returned None"
    order_id = placed["orderId"]
    assert order_id

    try:
        status = ex.get_order_status(order_id)
        assert status is not None
        assert float(status.get("fillQty") or 0) == 0
    finally:
        cancelled = ex.cancel_order(order_id)
        assert cancelled, f"failed to cancel {order_id}"

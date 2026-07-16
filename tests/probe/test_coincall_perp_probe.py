"""
Coincall futures endpoint probes (skip if credentials missing).

Usage::

    .venv/bin/python -m pytest tests/probe/test_coincall_perp_probe.py -m probe -v
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from dotenv import dotenv_values

pytestmark = pytest.mark.probe

_ROOT = Path(__file__).resolve().parents[2]
_DOTENV = dotenv_values(_ROOT / ".env")
sys.path.insert(0, str(_ROOT))


def _load_accounts_registry():
    try:
        import tomllib
    except ImportError:
        import tomli as tomllib  # type: ignore
    path = _ROOT / "accounts.toml"
    if not path.is_file():
        pytest.skip("accounts.toml not found")
    with open(path, "rb") as f:
        return tomllib.load(f)


def _coincall_components():
    registry = _load_accounts_registry()
    # Prefer production main account used by existing live tests
    name = "coincall-main" if "coincall-main" in registry else next(iter(registry))
    entry = registry[name]
    key = _DOTENV.get(entry["api_key_env"], "")
    secret = _DOTENV.get(entry["api_secret_env"], "")
    if not key or not secret or "paste_your" in key:
        pytest.skip(f"{entry['api_key_env']} not set in .env")
    from cryoexecute.exchanges.coincall import build_coincall

    return build_coincall(
        api_key=key,
        api_secret=secret,
        environment=entry.get("environment", "production"),
    )


def test_futures_symbols_include_btcusd():
    components = _coincall_components()
    response = components["auth"].get("/open/futures/market/symbol/v1")
    assert components["auth"].is_successful(response)
    data = response.get("data") or []
    symbols = {
        (d.get("symbol") or d.get("displayName") or "").upper()
        for d in data
        if isinstance(d, dict)
    }
    assert any("BTC" in s for s in symbols), f"no BTC futures in {symbols}"


def test_futures_orderbook_via_adapter():
    components = _coincall_components()
    ob = components["market_data"].get_orderbook("BTCUSD")
    assert ob is not None
    assert ob.get("_currency") == "USD"
    assert isinstance(ob.get("bids"), list)


def test_futures_positions_endpoint():
    components = _coincall_components()
    positions = components["account"].get_positions()
    assert isinstance(positions, list)


def test_cancel_safe_far_futures_limit():
    components = _coincall_components()
    md = components["market_data"]
    ex = components["executor"]
    ob = md.get_orderbook("BTCUSD")
    assert ob is not None
    best_bid = float(ob["bids"][0]["price"]) if ob.get("bids") else float(ob["mark"])
    far_price = max(100.0, best_bid * 0.5)
    far_price = round(int(far_price / 0.1) * 0.1, 1)

    placed = ex.place_order(
        symbol="BTCUSD",
        qty=0.001,
        side="buy",
        order_type=1,
        price=far_price,
    )
    assert placed is not None
    order_id = placed["orderId"]
    try:
        status = ex.get_order_status(order_id)
        assert status is not None
    finally:
        assert ex.cancel_order(order_id)

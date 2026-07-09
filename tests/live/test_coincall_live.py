"""
Live tests: Coincall production API (coincall-main and coincall-sub).

Places a non-filling 1DTE ATM buy at minimum qty, then cancels.

Usage::

    cd CryoExecute
    .venv/bin/python -m pytest tests/live/test_coincall_live.py -m live -v

Requires COINCALL_API_KEY_PROD / COINCALL_API_SECRET_PROD and
COINCALL_API_KEY_PRODSUB / COINCALL_API_SECRET_PRODSUB in .env
(seeded from CryoTrader).
"""

from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path

import pytest
from dotenv import dotenv_values

pytestmark = pytest.mark.live

_ROOT = Path(__file__).resolve().parents[2]
_DOTENV = dotenv_values(_ROOT / ".env")

sys.path.insert(0, str(_ROOT))

log = logging.getLogger(__name__)

ACCOUNT_NAMES = ["coincall-main", "coincall-sub"]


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


def _credentials_for(account_name: str):
    registry = _load_accounts_registry()
    if account_name not in registry:
        pytest.skip(f"account {account_name} not in accounts.toml")
    entry = registry[account_name]
    key = _DOTENV.get(entry["api_key_env"], "")
    secret = _DOTENV.get(entry["api_secret_env"], "")
    if not key or not secret:
        pytest.skip(
            f"{entry['api_key_env']} / {entry['api_secret_env']} not set in .env"
        )
    return key, secret, entry["environment"]


@pytest.fixture(scope="module", params=ACCOUNT_NAMES)
def coincall_components(request):
    from cryoexecute.exchanges.coincall import build_coincall

    account_name = request.param
    api_key, api_secret, environment = _credentials_for(account_name)
    components = build_coincall(
        api_key=api_key,
        api_secret=api_secret,
        environment=environment,
    )
    components["account_name"] = account_name
    return components


def test_auth_reachable(coincall_components):
    auth = coincall_components["auth"]
    assert auth.reachable is True


def test_market_data_index_and_orderbook(coincall_components):
    md = coincall_components["market_data"]
    index = md.get_index_price("BTC")
    assert index and index > 0

    symbol = _find_1dte_atm_option(md)
    ob = md.get_option_orderbook(symbol)
    assert ob is not None
    assert ob.get("_currency") == "USD"


def test_coincall_executor_from_config_smoke(coincall_components, tmp_path_factory):
    from cryoexecute import CoincallExecutor, load_config

    account_name = coincall_components["account_name"]
    cfg_dir = tmp_path_factory.mktemp(f"cfg_{account_name}")
    accounts_src = _ROOT / "accounts.toml"
    if accounts_src.is_file():
        (cfg_dir / "accounts.toml").write_text(accounts_src.read_text())

    toml = f"""
[account]
name = "{account_name}"
exchange = "coincall"
environment = "production"

[execution]
preset = "fast"

[logging]
level = "WARNING"
"""
    cfg_path = cfg_dir / "execute.toml"
    cfg_path.write_text(toml)

    # Load with dotenv from repo root
    os.environ.update({k: v for k, v in _DOTENV.items() if v})
    cfg = load_config(str(cfg_path), load_dotenv=False)
    ex = CoincallExecutor(cfg)
    assert ex._order_manager is not None


def test_place_1dte_atm_non_filling_order(coincall_components):
    executor = coincall_components["executor"]
    md = coincall_components["market_data"]
    account_name = coincall_components["account_name"]

    symbol = _find_1dte_atm_option(md)
    details = md.get_option_details(symbol)
    mark = float(details.get("markPrice", 0) if details else 0)
    assert mark > 0, f"No mark for {symbol}"

    # Price far below market — should not fill
    far_price = max(0.01, round(mark * 0.01, 2))
    client_id = str(int(time.time() * 1000) % 1_000_000_000)

    order_id = None
    try:
        result = executor.place_order(
            symbol=symbol,
            qty=0.01,
            side="buy",
            price=far_price,
            client_order_id=client_id,
        )
        assert result is not None, "place_order returned None"
        order_id = result["orderId"]
        log.info(
            "[%s] placed %s buy 0.01 @ $%s order_id=%s",
            account_name, symbol, far_price, order_id,
        )

        status = executor.get_order_status(order_id)
        assert status is not None
        assert int(status.get("state", -1)) in (0, 2)  # NEW or PARTIAL (unfilled)
        assert float(status.get("fillQty", 0)) == 0.0
    finally:
        if order_id:
            cancelled = executor.cancel_order(order_id)
            assert cancelled is True, f"Failed to cancel order {order_id}"
            time.sleep(0.5)
            final = executor.get_order_status(order_id)
            if final is not None:
                assert int(final.get("state", -1)) in (3, 4, 5)  # cancelled family


def _find_1dte_atm_option(market_data) -> str:
    """Return symbol of ~1DTE ATM call (strike nearest spot)."""
    spot = market_data.get_index_price("BTC")
    assert spot and spot > 0, "Cannot get BTC index price"

    instruments = market_data.get_option_instruments("BTC")
    assert instruments, "No option instruments available"

    now = time.time()
    candidates = []
    for inst in instruments:
        name = inst.get("symbolName", "")
        if not name.endswith("-C"):
            continue
        strike = float(inst.get("strike", 0) or 0)
        if strike <= 0:
            continue
        expiry_ts = inst.get("expirationTimestamp", 0)
        if not expiry_ts:
            continue
        dte = (expiry_ts / 1000 - now) / 86400
        if 0.5 <= dte <= 1.5:
            candidates.append((abs(strike - spot), name, strike, dte))

    if not candidates:
        pytest.skip("No ~1DTE ATM option found (weekend/holiday?)")

    candidates.sort(key=lambda x: x[0])
    symbol = candidates[0][1]
    log.info(
        "Selected 1DTE ATM: %s strike=%s dte=%.2f",
        symbol, candidates[0][2], candidates[0][3],
    )
    return symbol

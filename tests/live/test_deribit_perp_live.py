"""
Live Deribit testnet: three BTC-PERPETUAL market roundtrips.

Each cycle: buy 0.1 BTC at market → sleep 3s → close at market → assert flat.

Usage::

    .venv/bin/python -m pytest tests/live/test_deribit_perp_live.py -m live -v

Requires DERIBIT_CLIENT_ID_TEST / DERIBIT_CLIENT_SECRET_TEST in .env.
"""

from __future__ import annotations

import logging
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

SYMBOL = "BTC-PERPETUAL"
QTY = 0.1
ROUNDTRIPS = 3


def _client_credentials():
    client_id = _DOTENV.get("DERIBIT_CLIENT_ID_TEST") or ""
    client_secret = _DOTENV.get("DERIBIT_CLIENT_SECRET_TEST") or ""
    if not client_id or not client_secret:
        pytest.skip("DERIBIT_CLIENT_ID_TEST / DERIBIT_CLIENT_SECRET_TEST not set")
    return client_id, client_secret


@pytest.fixture(scope="module")
def deribit_executor(tmp_path_factory):
    from cryoexecute.config import AccountConfig, ExecuteConfig, ExecutionSettings, LoggingConfig
    from cryoexecute.executor import DeribitExecutor

    client_id, client_secret = _client_credentials()
    cfg = ExecuteConfig(
        account=AccountConfig(
            exchange="deribit",
            environment="testnet",
            client_id=client_id,
            client_secret=client_secret,
        ),
        execution=ExecutionSettings(
            poll_interval_sec=0.5,
            cancel_on_timeout=True,
            preset="market",
        ),
        logging=LoggingConfig(level="INFO"),
    )
    return DeribitExecutor(cfg)


def test_preflight_orderbook(deribit_executor):
    ob = deribit_executor._market_data.get_orderbook(SYMBOL)
    assert ob is not None
    assert float(ob.get("mark") or 0) > 0
    assert ob.get("bids") or ob.get("asks")


@pytest.mark.parametrize("cycle", range(1, ROUNDTRIPS + 1))
def test_perp_market_roundtrip(deribit_executor, cycle):
    """Open 0.1 BTC perpetual at market, wait 3s, close at market."""
    # Ensure flat before open
    pos = deribit_executor.get_position(SYMBOL)
    if pos is not None and abs(float(pos.get("size") or 0)) > 0:
        log.warning("Cycle %s: flattening leftover position before open", cycle)
        flat = deribit_executor.close(SYMBOL)
        assert flat.success, f"pre-flat failed: {flat.error}"

    open_res = deribit_executor.buy(SYMBOL, QTY)
    log.info(
        "Cycle %s open: status=%s filled=%s req=%s err=%s",
        cycle,
        open_res.status,
        open_res.filled_qty,
        open_res.requested_qty,
        open_res.error,
    )
    assert open_res.success, f"open failed: {open_res.error}"
    assert open_res.filled_qty == pytest.approx(QTY, rel=0.15, abs=0.02)

    pos = deribit_executor.get_position(SYMBOL)
    assert pos is not None, "expected open position after buy"
    assert abs(float(pos.get("size_currency") or 0)) == pytest.approx(
        QTY, rel=0.15, abs=0.02
    )

    time.sleep(3)

    close_res = deribit_executor.close(SYMBOL)
    log.info(
        "Cycle %s close: status=%s filled=%s err=%s",
        cycle,
        close_res.status,
        close_res.filled_qty,
        close_res.error,
    )
    assert close_res.success, f"close failed: {close_res.error}"

    pos_after = deribit_executor.get_position(SYMBOL)
    assert pos_after is None, f"expected flat after close, got {pos_after}"

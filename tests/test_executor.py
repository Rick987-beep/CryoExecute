"""Tests for DeribitExecutor facade (mocked exchange layer)."""

from unittest.mock import MagicMock, patch

import pytest

from cryoexecute.config import load_config
from cryoexecute.execution.fill_result import FillResult, FillStatus, LegFillSnapshot
from cryoexecute.execution.currency import Currency, Price


@pytest.fixture
def mock_config(phases_config_file):
    return load_config(str(phases_config_file), load_dotenv=False)


def test_buy_delegates_to_fill_manager(mock_config):
    filled_leg = LegFillSnapshot(
        symbol="BTC-1JAN26-100000-C",
        side="buy",
        qty=0.1,
        filled_qty=0.1,
        fill_price=Price(0.011, Currency.BTC),
        order_id="ORD-1",
        fee=Price(0.0001, Currency.BTC),
    )
    pending = FillResult(
        status=FillStatus.PENDING,
        legs=[filled_leg],
        phase_index=1,
        phase_total=1,
        phase_pricing="aggressive",
        elapsed_seconds=0.0,
    )
    filled = FillResult(
        status=FillStatus.FILLED,
        legs=[filled_leg],
        phase_index=1,
        phase_total=1,
        phase_pricing="aggressive",
        elapsed_seconds=1.0,
    )

    mock_mgr = MagicMock()
    mock_mgr.place_all.return_value = pending
    mock_mgr.check.return_value = filled

    mock_components = {
        "market_data": MagicMock(),
        "executor": MagicMock(),
        "state_map": {},
    }

    with patch("cryoexecute.executor.build_deribit", return_value=mock_components), \
         patch("cryoexecute.executor.FillManager", return_value=mock_mgr), \
         patch("cryoexecute.executor.time.sleep"):
        from cryoexecute.executor import DeribitExecutor
        ex = DeribitExecutor(mock_config)
        result = ex.buy("BTC-1JAN26-100000-C", 0.1)

    assert result.status == "filled"
    assert result.filled_qty == 0.1
    assert result.avg_price_btc == 0.011
    assert result.fee_btc == 0.0001
    mock_mgr.place_all.assert_called_once()


def test_sell_uses_reduce_only_from_config(config_dir):
    cfg = load_config(str(config_dir / "execute.toml"), load_dotenv=False)
    cfg.execution.sell_reduce_only = True

    mock_mgr = MagicMock()
    mock_mgr.place_all.return_value = FillResult(
        status=FillStatus.FAILED,
        legs=[],
        phase_index=1,
        phase_total=1,
        phase_pricing="aggressive",
        elapsed_seconds=0.0,
        error="simulated",
    )

    mock_components = {
        "market_data": MagicMock(),
        "executor": MagicMock(),
        "state_map": {},
    }

    with patch("cryoexecute.executor.build_deribit", return_value=mock_components), \
         patch("cryoexecute.executor.FillManager", return_value=mock_mgr), \
         patch("cryoexecute.executor.time.sleep"):
        from cryoexecute.executor import DeribitExecutor
        ex = DeribitExecutor(cfg)
        ex.sell("BTC-1JAN26-100000-C", 0.1)

    kwargs = mock_mgr.place_all.call_args.kwargs
    assert kwargs["reduce_only"] is True
    assert kwargs["purpose"].value == "close_leg"

"""Tests for CoincallExecutor facade (mocked exchange layer)."""

from unittest.mock import MagicMock, patch

from cryoexecute.config import load_config
from cryoexecute.execution.fill_result import FillResult, FillStatus, LegFillSnapshot
from cryoexecute.execution.currency import Currency, Price


def test_buy_delegates_to_fill_manager(coincall_config_dir):
    cfg = load_config(str(coincall_config_dir / "execute.toml"), load_dotenv=False)
    filled_leg = LegFillSnapshot(
        symbol="BTCUSD-28MAR26-100000-C",
        side="buy",
        qty=0.01,
        filled_qty=0.01,
        fill_price=Price(105.0, Currency.USD),
        order_id="ORD-1",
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
    mock_mgr.place_all.return_value = filled
    mock_mgr.check.return_value = filled
    mock_components = {
        "market_data": MagicMock(),
        "executor": MagicMock(),
        "state_map": {},
    }

    with patch("cryoexecute.executor.build_coincall", return_value=mock_components), \
         patch("cryoexecute.executor.FillManager", return_value=mock_mgr), \
         patch("cryoexecute.executor.time.sleep"):
        from cryoexecute.executor import CoincallExecutor
        ex = CoincallExecutor(cfg)
        result = ex.buy("BTCUSD-28MAR26-100000-C", 0.01)

    assert result.status == "filled"
    assert result.avg_price == 105.0
    assert result.price_currency == "USD"
    assert result.avg_price_btc is None

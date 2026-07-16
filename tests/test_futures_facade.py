"""Facade tests for futures/perp sizing, market guard, and close()."""

from unittest.mock import MagicMock, patch

import pytest

from cryoexecute.config import load_config
from cryoexecute.execution.currency import Currency, Price
from cryoexecute.execution.fill_result import FillResult, FillStatus, LegFillSnapshot


def _market_config(tmp_path):
    path = tmp_path / "execute.toml"
    path.write_text(
        """
        [account]
        exchange = "deribit"
        environment = "testnet"
        client_id = "x"
        client_secret = "y"

        [execution]
        preset = "market"
        poll_interval_sec = 0.01
        """,
        encoding="utf-8",
    )
    return load_config(str(path), load_dotenv=False)


def test_market_preset_refused_on_option(tmp_path):
    cfg = _market_config(tmp_path)
    mock_components = {
        "market_data": MagicMock(),
        "executor": MagicMock(),
        "account": MagicMock(),
        "state_map": {},
    }
    with patch("cryoexecute.executor.build_deribit", return_value=mock_components):
        from cryoexecute.executor import DeribitExecutor
        ex = DeribitExecutor(cfg)
        with pytest.raises(ValueError, match="only supported for perpetuals/futures"):
            ex.buy("BTC-28MAR26-100000-C", 0.1)


def test_perp_default_refused_on_option(tmp_path):
    path = tmp_path / "execute.toml"
    path.write_text(
        """
        [account]
        exchange = "deribit"
        environment = "testnet"
        client_id = "x"
        client_secret = "y"

        [execution]
        preset = "perp_default"
        """,
        encoding="utf-8",
    )
    cfg = load_config(str(path), load_dotenv=False)
    mock_components = {
        "market_data": MagicMock(),
        "executor": MagicMock(),
        "account": MagicMock(),
        "state_map": {},
    }
    with patch("cryoexecute.executor.build_deribit", return_value=mock_components):
        from cryoexecute.executor import DeribitExecutor
        ex = DeribitExecutor(cfg)
        with pytest.raises(ValueError, match="perp_default"):
            ex.buy("BTC-28MAR26-100000-C", 0.1)


def test_perp_buy_converts_inverse_amount(tmp_path):
    cfg = _market_config(tmp_path)
    md = MagicMock()
    md.get_ticker.return_value = {"mark_price": 64000.0}
    md.get_instrument.return_value = {"contract_size": 10.0, "tick_size": 0.5}
    md.get_orderbook.return_value = {
        "bids": [{"price": 63999.0, "qty": 1}],
        "asks": [{"price": 64001.0, "qty": 1}],
        "mark": 64000.0,
        "_currency": "USD",
    }

    filled_leg = LegFillSnapshot(
        symbol="BTC-PERPETUAL",
        side="buy",
        qty=6400.0,
        filled_qty=6400.0,
        fill_price=Price(64000.0, Currency.USD),
        order_id="P1",
    )
    filled = FillResult(
        status=FillStatus.FILLED,
        legs=[filled_leg],
        phase_index=1,
        phase_total=1,
        phase_pricing="market",
        elapsed_seconds=0.5,
    )
    mock_mgr = MagicMock()
    mock_mgr.place_all.return_value = filled
    mock_mgr.check.return_value = filled

    mock_components = {
        "market_data": md,
        "executor": MagicMock(),
        "account": MagicMock(),
        "state_map": {},
    }

    with patch("cryoexecute.executor.build_deribit", return_value=mock_components), \
         patch("cryoexecute.executor.FillManager", return_value=mock_mgr), \
         patch("cryoexecute.executor.time.sleep"):
        from cryoexecute.executor import DeribitExecutor
        ex = DeribitExecutor(cfg)
        result = ex.buy("BTC-PERPETUAL", 0.1)

    assert result.status == "filled"
    assert result.requested_qty == 0.1
    assert result.filled_qty == pytest.approx(0.1)
    assert result.price_currency == "USD"
    legs = mock_mgr.place_all.call_args.kwargs["legs"]
    assert legs[0]["qty"] == 6400.0


def test_close_uses_position_and_reduce_only(tmp_path):
    cfg = _market_config(tmp_path)
    account = MagicMock()
    account.get_position.return_value = {
        "symbol": "BTC-PERPETUAL",
        "size": 6400.0,
        "size_currency": 0.1,
        "direction": "buy",
        "mark_price": 64000.0,
    }
    md = MagicMock()
    md.get_ticker.return_value = {"mark_price": 64000.0}
    md.get_instrument.return_value = {"contract_size": 10.0}

    filled = FillResult(
        status=FillStatus.FILLED,
        legs=[
            LegFillSnapshot(
                symbol="BTC-PERPETUAL",
                side="sell",
                qty=6400.0,
                filled_qty=6400.0,
                fill_price=Price(64000.0, Currency.USD),
                order_id="C1",
            )
        ],
        phase_index=1,
        phase_total=1,
        phase_pricing="market",
        elapsed_seconds=0.2,
    )
    mock_mgr = MagicMock()
    mock_mgr.place_all.return_value = filled

    mock_components = {
        "market_data": md,
        "executor": MagicMock(),
        "account": account,
        "state_map": {},
    }

    with patch("cryoexecute.executor.build_deribit", return_value=mock_components), \
         patch("cryoexecute.executor.FillManager", return_value=mock_mgr), \
         patch("cryoexecute.executor.time.sleep"):
        from cryoexecute.executor import DeribitExecutor
        ex = DeribitExecutor(cfg)
        result = ex.close("BTC-PERPETUAL")

    assert result.status == "filled"
    kwargs = mock_mgr.place_all.call_args.kwargs
    assert kwargs["reduce_only"] is True
    assert kwargs["legs"][0]["side"] == "sell"

"""Backward compatibility tests for 0.1.x Deribit users upgrading to 0.2.0."""

import json
import textwrap
from io import StringIO
from unittest.mock import MagicMock, patch

import pytest

from cryoexecute.config import load_config
from cryoexecute.execution.fill_result import FillResult, FillStatus, LegFillSnapshot
from cryoexecute.execution.currency import Currency, Price


def test_legacy_toml_with_deribit_credentials_infers_deribit(tmp_path):
    """Legacy execute.toml with client_id/secret and no exchange → deribit."""
    toml = textwrap.dedent(
        """
        [account]
        environment = "testnet"
        client_id = "legacy-id"
        client_secret = "legacy-secret"

        [execution]
        preset = "fast"
        """
    )
    path = tmp_path / "execute.toml"
    path.write_text(toml)
    cfg = load_config(str(path), load_dotenv=False)
    assert cfg.account.exchange == "deribit"
    assert cfg.account.client_id == "legacy-id"


def test_deribit_executor_constructs_with_legacy_config(phases_config_file):
    mock_components = {
        "market_data": MagicMock(),
        "executor": MagicMock(),
        "state_map": {},
    }
    with patch("cryoexecute.executor.build_deribit", return_value=mock_components):
        from cryoexecute.executor import DeribitExecutor
        cfg = load_config(str(phases_config_file), load_dotenv=False)
        assert cfg.account.exchange == "deribit"
        ex = DeribitExecutor(cfg)
        assert ex._order_manager is not None


def test_execution_result_avg_price_btc_on_deribit_fill():
    leg = LegFillSnapshot(
        symbol="BTC-1JAN26-100000-C",
        side="buy",
        qty=0.1,
        filled_qty=0.1,
        fill_price=Price(0.011, Currency.BTC),
        order_id="1",
    )
    result = FillResult(
        status=FillStatus.FILLED,
        legs=[leg],
        phase_index=1,
        phase_total=1,
        phase_pricing="aggressive",
        elapsed_seconds=1.0,
    )
    from cryoexecute.executor import _to_execution_result
    er = _to_execution_result(result, "BTC-1JAN26-100000-C", "buy", 0.1, 0.0)
    assert er.avg_price_btc == 0.011
    assert er.avg_price == 0.011
    assert er.price_currency == "BTC"
    assert er.success is True


def test_cli_json_includes_avg_price_btc(phases_config_file):
    filled_leg = LegFillSnapshot(
        symbol="BTC-1JAN26-100000-C",
        side="buy",
        qty=0.1,
        filled_qty=0.1,
        fill_price=Price(0.011, Currency.BTC),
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

    with patch("cryoexecute.executor.build_deribit", return_value=mock_components), \
         patch("cryoexecute.executor.FillManager", return_value=mock_mgr), \
         patch("cryoexecute.executor.time.sleep"), \
         patch("sys.argv", [
             "cryoexecute",
             "--config", str(phases_config_file),
             "buy", "BTC-1JAN26-100000-C", "0.1",
         ]):
        from cryoexecute.__main__ import main
        buf = StringIO()
        with patch("sys.stdout", buf):
            code = main()
    payload = json.loads(buf.getvalue())
    assert code == 0
    assert "avg_price_btc" in payload
    assert payload["avg_price_btc"] == 0.011

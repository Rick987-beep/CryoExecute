"""Unit tests for market preset and market FillManager path."""

import time
from unittest.mock import MagicMock

import pytest

from cryoexecute.config import load_config
from cryoexecute.execution.fill_manager import FillManager
from cryoexecute.execution.fill_result import FillStatus
from cryoexecute.execution.profiles import ExecutionProfile, PhaseConfig
from cryoexecute.order_manager import OrderManager, OrderPurpose, OrderRecord, OrderStatus
from cryoexecute.presets import PRESETS


def test_option_default_and_fast_unchanged():
    default = PRESETS["default"]
    assert len(default) == 3
    assert [p.pricing for p in default] == ["passive", "fair", "aggressive"]
    assert [p.duration_seconds for p in default] == [120.0, 120.0, 180.0]
    assert default[2].buffer_pct == 2.0
    assert default[0].reprice_interval == 60.0

    fast = PRESETS["fast"]
    assert len(fast) == 1
    assert fast[0].pricing == "aggressive"
    assert fast[0].buffer_pct == 2.0
    assert fast[0].reprice_interval == 15.0
    assert fast[0].duration_seconds == 60.0


def test_perp_default_and_fast_schedules():
    default = PRESETS["perp_default"]
    assert len(default) == 3
    assert [p.pricing for p in default] == ["passive", "fair", "aggressive"]
    assert all(p.duration_seconds == 60.0 for p in default)
    assert all(p.reprice_interval == 10.0 for p in default)
    assert default[2].buffer_pct == 0.5

    fast = PRESETS["perp_fast"]
    assert len(fast) == 1
    assert fast[0].pricing == "aggressive"
    assert fast[0].buffer_pct == 0.5
    assert fast[0].reprice_interval == 10.0
    assert fast[0].duration_seconds == 60.0


def test_market_preset_exists():
    assert "market" in PRESETS
    phases = PRESETS["market"]
    assert len(phases) == 1
    assert phases[0].mode == "market"
    assert phases[0].duration_seconds == 30.0
    from cryoexecute.presets import DERIVATIVE_ONLY_PRESETS
    assert DERIVATIVE_ONLY_PRESETS == frozenset({"perp_default", "perp_fast", "market"})


def test_phase_config_allows_market():
    p = PhaseConfig(mode="market", duration_seconds=20)
    assert p.mode == "market"
    assert p.duration_seconds == 20


def test_phase_config_rejects_unknown_mode():
    with pytest.raises(ValueError, match="Unknown mode"):
        PhaseConfig(mode="ioc")


def test_config_builds_market_profile(tmp_path):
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
        """,
        encoding="utf-8",
    )
    cfg = load_config(str(path), load_dotenv=False)
    profile = cfg.build_profile()
    assert profile.name == "market"
    assert profile.open_phases[0].mode == "market"


def test_order_manager_passes_market_order_type():
    executor = MagicMock()
    executor.place_order.return_value = {
        "orderId": "M1",
        "fillQty": 10.0,
        "avgPrice": 64000.0,
        "_trades": [],
    }
    om = OrderManager(executor)
    rec = om.place_order(
        lifecycle_id="L1",
        leg_index=0,
        purpose=OrderPurpose.OPEN_LEG,
        symbol="BTC-PERPETUAL",
        side="buy",
        qty=10.0,
        price=None,
        order_type=2,
    )
    assert rec is not None
    assert rec.status == OrderStatus.FILLED
    kwargs = executor.place_order.call_args.kwargs
    assert kwargs["order_type"] == 2
    assert kwargs["price"] is None


def test_order_manager_limit_requires_price():
    executor = MagicMock()
    om = OrderManager(executor)
    rec = om.place_order(
        lifecycle_id="L1",
        leg_index=0,
        purpose=OrderPurpose.OPEN_LEG,
        symbol="BTC-PERPETUAL",
        side="buy",
        qty=10.0,
        price=None,
        order_type=1,
    )
    assert rec is None
    executor.place_order.assert_not_called()


def _make_om_market_fill(immediate_fill=True):
    om = MagicMock()
    om._orders = {}
    counter = [0]

    def place_order(
        lifecycle_id,
        leg_index,
        purpose,
        symbol,
        side,
        qty,
        price=None,
        reduce_only=False,
        order_type=1,
    ):
        counter[0] += 1
        oid = f"MKT-{counter[0]}"
        filled = qty if immediate_fill else 0.0
        status = OrderStatus.FILLED if immediate_fill else OrderStatus.LIVE
        rec = OrderRecord(
            order_id=oid,
            lifecycle_id=lifecycle_id,
            leg_index=leg_index,
            purpose=purpose,
            symbol=symbol,
            side=side,
            qty=qty,
            price=None,
            reduce_only=reduce_only,
            status=status,
            filled_qty=filled,
            avg_fill_price=64000.0 if immediate_fill else None,
            placed_at=time.time(),
        )
        om._orders[oid] = rec
        return rec

    om.place_order = MagicMock(side_effect=place_order)
    om.poll_order = MagicMock(side_effect=lambda oid: om._orders.get(oid))
    om.cancel_order = MagicMock(return_value=True)
    return om


def test_fill_manager_market_immediate_fill():
    om = _make_om_market_fill(immediate_fill=True)
    md = MagicMock()
    md.get_option_orderbook.return_value = {
        "bids": [{"price": 64000.0, "qty": 1}],
        "asks": [{"price": 64001.0, "qty": 1}],
        "mark": 64000.5,
        "_currency": "USD",
    }
    profile = ExecutionProfile(
        name="market",
        open_phases=[PhaseConfig(mode="market", duration_seconds=30)],
    )
    mgr = FillManager(om, md, profile=profile, direction="open")
    result = mgr.place_all(
        [{"symbol": "BTC-PERPETUAL", "qty": 10.0, "side": "buy"}],
        lifecycle_id="T-mkt",
        purpose=OrderPurpose.OPEN_LEG,
    )
    assert result.status == FillStatus.FILLED
    call_kwargs = om.place_order.call_args.kwargs
    assert call_kwargs["order_type"] == 2
    assert call_kwargs["price"] is None


def test_fill_manager_market_timeout_fails():
    om = _make_om_market_fill(immediate_fill=False)
    md = MagicMock()
    md.get_option_orderbook.return_value = {"_currency": "USD", "bids": [], "asks": []}
    profile = ExecutionProfile(
        name="market",
        open_phases=[PhaseConfig(mode="market", duration_seconds=5)],
    )
    mgr = FillManager(om, md, profile=profile, direction="open")
    result = mgr.place_all(
        [{"symbol": "BTC-PERPETUAL", "qty": 10.0, "side": "buy"}],
        lifecycle_id="T-mkt2",
        purpose=OrderPurpose.OPEN_LEG,
    )
    assert result.status == FillStatus.PENDING

    # Force phase timeout
    mgr._phase_started_at = time.time() - 100
    result = mgr.check()
    # grace tick first
    assert result.status in (FillStatus.PENDING, FillStatus.FAILED)
    if result.status == FillStatus.PENDING:
        result = mgr.check()
    assert result.status == FillStatus.FAILED

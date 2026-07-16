"""Unit tests for base-coin → exchange amount conversion."""

import pytest

from cryoexecute.sizing import (
    deribit_inverse_amount,
    exchange_amount_to_base,
    snap_to_multiple,
    to_exchange_amount,
)


def test_snap_to_multiple():
    assert snap_to_multiple(6403, 10) == 6400
    assert snap_to_multiple(6405, 10) == 6410
    assert snap_to_multiple(1, 10) == 10
    assert snap_to_multiple(0.0012, 0.001) == pytest.approx(0.001)


def test_deribit_inverse_amount_btc():
    # 0.1 BTC @ 64000 → 6400 USD
    assert deribit_inverse_amount(0.1, 64000.0, contract_size=10.0) == 6400.0


def test_deribit_inverse_amount_eth():
    assert deribit_inverse_amount(1.0, 3500.5, contract_size=1.0) == 3501.0
    assert deribit_inverse_amount(1.0, 3500.4, contract_size=1.0) == 3500.0


def test_to_exchange_amount_inverse_requires_mark():
    with pytest.raises(ValueError, match="mark_price"):
        to_exchange_amount(0.1, "BTC-PERPETUAL", "deribit")


def test_to_exchange_amount_inverse():
    amt = to_exchange_amount(
        0.1, "BTC-PERPETUAL", "deribit", mark_price=64000.0
    )
    assert amt == 6400.0
    assert amt % 10 == 0


def test_to_exchange_amount_linear_passthrough():
    assert to_exchange_amount(0.1, "BTC_USDC-PERPETUAL", "deribit") == 0.1


def test_to_exchange_amount_coincall_passthrough():
    assert to_exchange_amount(0.1, "BTCUSD", "coincall") == 0.1
    assert to_exchange_amount(0.1, "BTC-PERP", "coincall") == 0.1


def test_to_exchange_amount_option_passthrough():
    assert to_exchange_amount(0.5, "BTC-28MAR26-100000-C", "deribit") == 0.5


def test_exchange_amount_to_base_inverse():
    base = exchange_amount_to_base(
        6400.0, "BTC-PERPETUAL", "deribit", mark_price=64000.0
    )
    assert base == pytest.approx(0.1)


def test_meta_dict_accepted():
    amt = to_exchange_amount(
        0.1,
        "BTC-PERPETUAL",
        "deribit",
        instrument_meta={"mark_price": 50000.0, "contract_size": 10},
    )
    assert amt == 5000.0

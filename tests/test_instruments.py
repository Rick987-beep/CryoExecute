"""Unit tests for instrument kind detection and symbol normalization."""

import pytest

from cryoexecute.instruments import (
    KIND_FUTURE,
    KIND_OPTION,
    KIND_PERPETUAL,
    detect_kind,
    is_derivative,
    is_deribit_inverse,
    normalize_symbol,
    price_currency_for,
)


@pytest.mark.parametrize(
    "symbol,expected",
    [
        ("BTC-28MAR26-100000-C", KIND_OPTION),
        ("ETH-28MAR26-3000-P", KIND_OPTION),
        ("BTCUSD-10JUL26-63000-C", KIND_OPTION),
        ("BTC-PERPETUAL", KIND_PERPETUAL),
        ("ETH-PERPETUAL", KIND_PERPETUAL),
        ("BTC_USDC-PERPETUAL", KIND_PERPETUAL),
        ("BTCUSD", KIND_PERPETUAL),
        ("ETHUSD", KIND_PERPETUAL),
        ("BTC-PERP", KIND_PERPETUAL),
        ("btc-perp", KIND_PERPETUAL),
        ("BTC-25DEC26", KIND_FUTURE),
        ("ETH-28MAR25", KIND_FUTURE),
        ("BTC_USDC-25DEC26", KIND_FUTURE),
    ],
)
def test_detect_kind(symbol, expected):
    assert detect_kind(symbol) == expected


def test_normalize_coincall_alias():
    assert normalize_symbol("BTC-PERP", exchange="coincall") == "BTCUSD"
    assert normalize_symbol("eth-perp") == "ETHUSD"


def test_is_derivative():
    assert is_derivative("BTC-PERPETUAL")
    assert is_derivative("BTC-25DEC26")
    assert not is_derivative("BTC-28MAR26-100000-C")


def test_is_deribit_inverse():
    assert is_deribit_inverse("BTC-PERPETUAL")
    assert is_deribit_inverse("BTC-25DEC26")
    assert not is_deribit_inverse("BTC_USDC-PERPETUAL")
    assert not is_deribit_inverse("BTC-28MAR26-100000-C")


def test_price_currency():
    assert price_currency_for("BTC-PERPETUAL", "deribit") == "USD"
    assert price_currency_for("BTC_USDC-PERPETUAL", "deribit") == "USDC"
    assert price_currency_for("BTC-28MAR26-100000-C", "deribit") == "BTC"
    assert price_currency_for("BTCUSD", "coincall") == "USD"


def test_unknown_symbol_raises():
    with pytest.raises(ValueError, match="Cannot detect"):
        detect_kind("NOT-A-REAL-SYMBOL")


def test_empty_symbol_raises():
    with pytest.raises(ValueError):
        normalize_symbol("")

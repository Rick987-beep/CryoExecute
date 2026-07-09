"""Shared test fixtures for cryoexecute."""

import os
import textwrap
from pathlib import Path

import pytest


@pytest.fixture
def config_dir(tmp_path):
    """Temporary directory with a valid execute.toml."""
    toml = textwrap.dedent(
        """
        [account]
        environment = "testnet"
        client_id = "test-id"
        client_secret = "test-secret"

        [execution]
        poll_interval_sec = 1.0
        preset = "fast"

        [logging]
        level = "WARNING"
        """
    )
    path = tmp_path / "execute.toml"
    path.write_text(toml, encoding="utf-8")
    return tmp_path


@pytest.fixture
def phases_config_file(tmp_path):
    """Config with explicit [[phases]] instead of preset."""
    toml = textwrap.dedent(
        """
        [account]
        environment = "testnet"
        client_id = "cid"
        client_secret = "sec"

        [[phases]]
        pricing = "aggressive"
        duration_sec = 30
        """
    )
    path = tmp_path / "execute.toml"
    path.write_text(toml, encoding="utf-8")
    return path


@pytest.fixture
def coincall_config_dir(tmp_path):
    """Temporary directory with Coincall execute.toml and accounts.toml."""
    accounts = textwrap.dedent(
        """
        [coincall-main]
        exchange = "coincall"
        environment = "production"
        api_key_env = "TEST_CC_KEY"
        api_secret_env = "TEST_CC_SECRET"
        """
    )
    (tmp_path / "accounts.toml").write_text(accounts, encoding="utf-8")

    os.environ["TEST_CC_KEY"] = "cc-key"
    os.environ["TEST_CC_SECRET"] = "cc-secret"

    toml = textwrap.dedent(
        """
        [account]
        name = "coincall-main"
        exchange = "coincall"
        environment = "production"

        [execution]
        preset = "fast"

        [logging]
        level = "WARNING"
        """
    )
    path = tmp_path / "execute.toml"
    path.write_text(toml, encoding="utf-8")
    return tmp_path


def usd_orderbook_mock():
    """Coincall-shaped USD orderbook for FillManager tests."""
    return {
        "bids": [{"price": 100.0, "qty": 1.0}],
        "asks": [{"price": 110.0, "qty": 1.0}],
        "mark": 105.0,
        "_currency": "USD",
        "_index_price": 95000.0,
    }

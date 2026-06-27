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

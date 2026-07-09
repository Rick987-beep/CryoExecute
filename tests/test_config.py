"""Tests for execute.toml configuration loading."""

import os
import textwrap

import pytest

from cryoexecute.config import load_config


def test_load_preset_config(config_dir):
    cfg = load_config(str(config_dir / "execute.toml"), load_dotenv=False)
    assert cfg.account.client_id == "test-id"
    assert cfg.execution.preset == "fast"
    profile = cfg.build_profile()
    assert len(profile.open_phases) == 1
    assert profile.open_phases[0].pricing == "aggressive"


def test_load_phases_config(phases_config_file):
    cfg = load_config(str(phases_config_file), load_dotenv=False)
    assert cfg.execution.preset is None
    assert len(cfg.phases) == 1
    assert cfg.total_timeout_sec >= 30


def test_env_var_expansion(tmp_path):
    os.environ["TEST_DERIBIT_ID"] = "expanded-id"
    os.environ["TEST_DERIBIT_SECRET"] = "expanded-secret"
    toml = textwrap.dedent(
        """
        [account]
        environment = "testnet"
        client_id = "${TEST_DERIBIT_ID}"
        client_secret = "${TEST_DERIBIT_SECRET}"

        [[phases]]
        pricing = "passive"
        duration_sec = 15
        """
    )
    path = tmp_path / "execute.toml"
    path.write_text(toml)
    cfg = load_config(str(path), load_dotenv=False)
    assert cfg.account.client_id == "expanded-id"
    assert cfg.account.client_secret == "expanded-secret"


def test_rejects_missing_credentials(tmp_path):
    toml = textwrap.dedent(
        """
        [account]
        exchange = "deribit"
        environment = "testnet"
        client_id = ""
        client_secret = ""

        [[phases]]
        pricing = "passive"
        duration_sec = 30
        """
    )
    path = tmp_path / "execute.toml"
    path.write_text(toml)
    with pytest.raises(ValueError, match="client_id"):
        load_config(str(path), load_dotenv=False)


def test_rejects_too_many_phases(tmp_path):
    toml = textwrap.dedent(
        """
        [account]
        environment = "testnet"
        client_id = "a"
        client_secret = "b"

        [[phases]]
        pricing = "passive"
        duration_sec = 30

        [[phases]]
        pricing = "fair"
        duration_sec = 30

        [[phases]]
        pricing = "aggressive"
        duration_sec = 30

        [[phases]]
        pricing = "aggressive"
        duration_sec = 30
        """
    )
    path = tmp_path / "execute.toml"
    path.write_text(toml)
    with pytest.raises(ValueError, match="at most 3"):
        load_config(str(path), load_dotenv=False)


def test_unknown_preset(tmp_path):
    toml = textwrap.dedent(
        """
        [account]
        environment = "testnet"
        client_id = "a"
        client_secret = "b"

        [execution]
        preset = "nonexistent"
        """
    )
    path = tmp_path / "execute.toml"
    path.write_text(toml)
    with pytest.raises(ValueError, match="Unknown preset"):
        load_config(str(path), load_dotenv=False)


def test_legacy_config_infers_deribit(config_dir):
    cfg = load_config(str(config_dir / "execute.toml"), load_dotenv=False)
    assert cfg.account.exchange == "deribit"


def test_coincall_config_with_account_name(coincall_config_dir):
    cfg = load_config(
        str(coincall_config_dir / "execute.toml"),
        load_dotenv=False,
    )
    assert cfg.account.exchange == "coincall"
    assert cfg.account.api_key == "cc-key"
    assert cfg.account.api_secret == "cc-secret"


def test_coincall_requires_api_credentials(tmp_path):
    toml = textwrap.dedent(
        """
        [account]
        exchange = "coincall"
        environment = "production"
        api_key = ""
        api_secret = ""

        [execution]
        preset = "fast"
        """
    )
    path = tmp_path / "execute.toml"
    path.write_text(toml)
    with pytest.raises(ValueError, match="api_key"):
        load_config(str(path), load_dotenv=False)

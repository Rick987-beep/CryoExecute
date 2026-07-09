"""
TOML configuration loader for cryoexecute.

All runtime settings — exchange account, execution phases, polling — live in
a single ``execute.toml`` file.  Secrets may use ``${ENV_VAR}`` placeholders
resolved from the process environment (optionally seeded from a ``.env`` file
in the same directory as the config).

Since 0.2.0: ``account.exchange`` defaults to coincall (production).
Legacy Deribit configs with ``client_id`` / ``client_secret`` and no
``exchange`` field are still inferred as deribit. Optional ``account.name``
resolves credentials via ``accounts.toml``.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import tomllib
except ImportError:  # Python < 3.11
    import tomli as tomllib  # type: ignore

from cryoexecute.execution.profiles import ExecutionProfile, PhaseConfig
from cryoexecute.presets import PRESETS

logger = logging.getLogger(__name__)

_ENV_PATTERN = re.compile(r"\$\{([^}]+)\}")
_MAX_PHASES = 3
_ALLOWED_ENVIRONMENTS = {"testnet", "production"}
_ALLOWED_EXCHANGES = {"deribit", "coincall"}
_ALLOWED_PRICING = PhaseConfig._ALLOWED_PRICING


@dataclass
class AccountConfig:
    """Exchange API credentials and venue."""

    # Defaults match execute.example.toml (coincall production).
    exchange: str = "coincall"
    environment: str = "production"
    name: Optional[str] = None
    # Deribit OAuth
    client_id: str = ""
    client_secret: str = ""
    # Coincall HMAC (since 0.2.0)
    api_key: str = ""
    api_secret: str = ""
    base_url: Optional[str] = None


@dataclass
class ExecutionSettings:
    """Runtime execution behaviour (not per-phase pricing)."""

    poll_interval_sec: float = 2.0
    cancel_on_timeout: bool = True
    sell_reduce_only: bool = False
    preset: Optional[str] = None


@dataclass
class LoggingConfig:
    level: str = "INFO"


@dataclass
class PhaseSpec:
    """One user-facing phase entry from execute.toml."""

    pricing: str
    duration_sec: float
    reprice_interval_sec: Optional[float] = None
    buffer_pct: float = 2.0
    fair_aggression: float = 0.0
    min_price_pct_of_fair: Optional[float] = None


@dataclass
class ExecuteConfig:
    """Fully resolved configuration ready for executor construction."""

    account: AccountConfig
    execution: ExecutionSettings
    logging: LoggingConfig
    buy_phases: List[PhaseSpec] = field(default_factory=list)
    sell_phases: List[PhaseSpec] = field(default_factory=list)
    phases: List[PhaseSpec] = field(default_factory=list)
    config_path: Optional[Path] = None

    def build_profile(self) -> ExecutionProfile:
        """Convert TOML phase specs (or preset) into an ExecutionProfile."""
        if self.execution.preset:
            raw = PRESETS.get(self.execution.preset)
            if raw is None:
                raise ValueError(
                    f"Unknown preset '{self.execution.preset}'. "
                    f"Available: {sorted(PRESETS)}"
                )
            open_phases = list(raw)
            close_phases = list(raw)
        else:
            buy_specs = self.buy_phases or self.phases
            sell_specs = self.sell_phases or self.phases
            if not buy_specs:
                raise ValueError("No phases configured — set [[phases]] or execution.preset")
            open_phases = [_spec_to_phase_config(s) for s in buy_specs]
            close_phases = [_spec_to_phase_config(s) for s in sell_specs]

        return ExecutionProfile(
            name=self.execution.preset or "from_config",
            open_phases=open_phases,
            close_phases=close_phases,
            open_atomic=True,
            close_best_effort=True,
        )

    @property
    def total_timeout_sec(self) -> float:
        """Sum of phase durations for the default (buy/open) path."""
        profile = self.build_profile()
        return sum(p.duration_seconds for p in profile.open_phases)


def load_config(path: str, load_dotenv: bool = True) -> ExecuteConfig:
    """
    Load and validate execute.toml.

    Args:
        path: Path to execute.toml (absolute or relative).
        load_dotenv: If True, load ``.env`` from the config file's directory
            before expanding ``${ENV_VAR}`` placeholders.

    Returns:
        ExecuteConfig ready for ``executor_from_config()``, ``CoincallExecutor``, or ``DeribitExecutor``.
    """
    config_path = Path(path).resolve()
    if not config_path.is_file():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    if load_dotenv:
        _load_dotenv_file(config_path.parent / ".env")

    with open(config_path, "rb") as f:
        raw = tomllib.load(f)

    raw = _expand_env_deep(raw)
    return _parse_config(raw, config_path)


def _load_dotenv_file(dotenv_path: Path) -> None:
    """Load KEY=VALUE pairs from .env without overriding existing env vars."""
    if not dotenv_path.is_file():
        return
    try:
        from dotenv import load_dotenv
        load_dotenv(dotenv_path, override=False)
        return
    except ImportError:
        pass
    for line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def _expand_env_deep(obj: Any) -> Any:
    """Recursively expand ${ENV_VAR} in string values."""
    if isinstance(obj, dict):
        return {k: _expand_env_deep(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_expand_env_deep(v) for v in obj]
    if isinstance(obj, str):
        return _expand_env_str(obj)
    return obj


def _expand_env_str(value: str) -> str:
    def repl(match: re.Match) -> str:
        key = match.group(1)
        if key not in os.environ:
            logger.warning("Environment variable %s is not set (used in config)", key)
        return os.environ.get(key, "")
    return _ENV_PATTERN.sub(repl, value)


def _find_accounts_toml(config_path: Path) -> Optional[Path]:
    """Locate accounts.toml next to execute.toml or in repo root."""
    for candidate in (config_path.parent / "accounts.toml", config_path.parent.parent / "accounts.toml"):
        if candidate.is_file():
            return candidate
    return None


def _load_named_account(name: str, config_path: Path) -> Dict[str, str]:
    """Resolve account.name via accounts.toml registry."""
    accounts_path = _find_accounts_toml(config_path)
    if accounts_path is None:
        raise ValueError(
            f"account.name is '{name}' but accounts.toml was not found "
            f"(looked next to {config_path})"
        )
    with open(accounts_path, "rb") as f:
        registry = tomllib.load(f)
    if name not in registry:
        raise ValueError(
            f"Unknown account name '{name}' in accounts.toml. "
            f"Available: {sorted(registry)}"
        )
    entry = registry[name]
    return {
        "exchange": str(entry.get("exchange", "")).lower(),
        "environment": str(entry.get("environment", "testnet")).lower(),
        "api_key_env": str(entry.get("api_key_env", "")),
        "api_secret_env": str(entry.get("api_secret_env", "")),
        "client_id_env": str(entry.get("client_id_env", entry.get("api_key_env", ""))),
        "client_secret_env": str(
            entry.get("client_secret_env", entry.get("api_secret_env", ""))
        ),
    }


def _parse_config(raw: Dict[str, Any], config_path: Path) -> ExecuteConfig:
    account_raw = raw.get("account", {})
    exec_raw = raw.get("execution", {})
    log_raw = raw.get("logging", {})

    account_name = account_raw.get("name") or None

    client_id = str(account_raw.get("client_id", "")).strip()
    client_secret = str(account_raw.get("client_secret", "")).strip()
    api_key = str(account_raw.get("api_key", "")).strip()
    api_secret = str(account_raw.get("api_secret", "")).strip()

    # Exchange: explicit > legacy Deribit credentials > coincall default.
    if account_raw.get("exchange"):
        exchange = str(account_raw.get("exchange")).lower()
    elif client_id or client_secret:
        exchange = "deribit"
    else:
        exchange = "coincall"

    if account_raw.get("environment"):
        environment = str(account_raw.get("environment")).lower()
    elif exchange == "coincall":
        environment = "production"
    else:
        environment = "testnet"

    if account_name:
        named = _load_named_account(str(account_name), config_path)
        if not account_raw.get("exchange"):
            exchange = named["exchange"] or exchange
        if not account_raw.get("environment"):
            environment = named["environment"] or environment
        if named.get("exchange") and named["exchange"] != exchange:
            raise ValueError(
                f"account.name '{account_name}' is exchange '{named['exchange']}' "
                f"but account.exchange is '{exchange}'"
            )
        if not api_key and named.get("api_key_env"):
            api_key = os.environ.get(named["api_key_env"], "").strip()
        if not api_secret and named.get("api_secret_env"):
            api_secret = os.environ.get(named["api_secret_env"], "").strip()
        if not client_id and named.get("client_id_env"):
            client_id = os.environ.get(named["client_id_env"], "").strip()
        if not client_secret and named.get("client_secret_env"):
            client_secret = os.environ.get(named["client_secret_env"], "").strip()

    account = AccountConfig(
        exchange=exchange,
        environment=environment,
        name=str(account_name) if account_name else None,
        client_id=client_id,
        client_secret=client_secret,
        api_key=api_key,
        api_secret=api_secret,
        base_url=account_raw.get("base_url") or None,
    )

    execution = ExecutionSettings(
        poll_interval_sec=float(exec_raw.get("poll_interval_sec", 2.0)),
        cancel_on_timeout=bool(exec_raw.get("cancel_on_timeout", True)),
        sell_reduce_only=bool(exec_raw.get("sell_reduce_only", False)),
        preset=(exec_raw.get("preset") or None),
    )

    logging_cfg = LoggingConfig(level=str(log_raw.get("level", "INFO")).upper())

    phases = [_parse_phase(p) for p in raw.get("phases", [])]
    buy_phases = [_parse_phase(p) for p in raw.get("buy_phases", [])]
    sell_phases = [_parse_phase(p) for p in raw.get("sell_phases", [])]

    cfg = ExecuteConfig(
        account=account,
        execution=execution,
        logging=logging_cfg,
        phases=phases,
        buy_phases=buy_phases,
        sell_phases=sell_phases,
        config_path=config_path,
    )
    _validate(cfg)
    return cfg


def _parse_phase(raw: Dict[str, Any]) -> PhaseSpec:
    return PhaseSpec(
        pricing=str(raw.get("pricing", "aggressive")),
        duration_sec=float(raw.get("duration_sec", raw.get("duration_seconds", 30))),
        reprice_interval_sec=(
            float(raw["reprice_interval_sec"])
            if "reprice_interval_sec" in raw
            else (
                float(raw["reprice_interval_seconds"])
                if "reprice_interval_seconds" in raw
                else None
            )
        ),
        buffer_pct=float(raw.get("buffer_pct", 2.0)),
        fair_aggression=float(raw.get("fair_aggression", 0.0)),
        min_price_pct_of_fair=(
            float(raw["min_price_pct_of_fair"])
            if raw.get("min_price_pct_of_fair") is not None
            else None
        ),
    )


def _spec_to_phase_config(spec: PhaseSpec) -> PhaseConfig:
    return PhaseConfig(
        pricing=spec.pricing,
        duration_seconds=spec.duration_sec,
        reprice_interval=spec.reprice_interval_sec or spec.duration_sec,
        buffer_pct=spec.buffer_pct,
        fair_aggression=spec.fair_aggression,
        min_price_pct_of_fair=spec.min_price_pct_of_fair,
    )


def _validate(cfg: ExecuteConfig) -> None:
    if cfg.account.exchange not in _ALLOWED_EXCHANGES:
        raise ValueError(
            f"account.exchange must be one of {sorted(_ALLOWED_EXCHANGES)}, "
            f"got '{cfg.account.exchange}'"
        )
    if cfg.account.environment not in _ALLOWED_ENVIRONMENTS:
        raise ValueError(
            f"account.environment must be one of {sorted(_ALLOWED_ENVIRONMENTS)}, "
            f"got '{cfg.account.environment}'"
        )

    if cfg.account.exchange == "deribit":
        if not cfg.account.client_id or not cfg.account.client_secret:
            raise ValueError(
                "account.client_id and account.client_secret are required for Deribit "
                "(set directly or via ${ENV_VAR} placeholders)"
            )
    elif cfg.account.exchange == "coincall":
        if not cfg.account.api_key or not cfg.account.api_secret:
            raise ValueError(
                "account.api_key and account.api_secret are required for Coincall "
                "(set directly, via ${ENV_VAR}, or account.name + accounts.toml)"
            )

    if cfg.execution.preset:
        if cfg.execution.preset not in PRESETS:
            raise ValueError(
                f"Unknown preset '{cfg.execution.preset}'. "
                f"Available: {sorted(PRESETS)}"
            )
        if cfg.phases or cfg.buy_phases or cfg.sell_phases:
            logger.warning(
                "execution.preset is set — ignoring [[phases]] / [[buy_phases]] / [[sell_phases]]"
            )
        return

    for label, specs in (
        ("phases", cfg.phases),
        ("buy_phases", cfg.buy_phases),
        ("sell_phases", cfg.sell_phases),
    ):
        if not specs:
            continue
        if len(specs) > _MAX_PHASES:
            raise ValueError(f"{label}: at most {_MAX_PHASES} phases allowed, got {len(specs)}")
        for i, spec in enumerate(specs, start=1):
            if spec.pricing not in _ALLOWED_PRICING:
                raise ValueError(
                    f"{label}[{i}].pricing '{spec.pricing}' invalid. "
                    f"Use one of: {sorted(_ALLOWED_PRICING)}"
                )
            if spec.duration_sec < 10:
                raise ValueError(f"{label}[{i}].duration_sec must be >= 10")

    if not cfg.phases and not cfg.buy_phases:
        raise ValueError(
            "Configure [[phases]] (1–3 entries) or set execution.preset"
        )

    if cfg.execution.poll_interval_sec <= 0:
        raise ValueError("execution.poll_interval_sec must be > 0")

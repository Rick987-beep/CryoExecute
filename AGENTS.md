# CryoExecute — Instructions for AI coding agents

This is a fully self-contained, standalone repository with no CryoTrader dependencies.

## Scope

- **In scope:** single-leg Deribit and Coincall BTC/ETH options, limit orders, phased repricing, `execute.toml` config.
- **Out of scope:** RFQ/block trades, multi-leg spreads, strategy logic, backtesting, lifecycle state machines.

## Phased execution and presets (read this first)

**Phased limit-order execution is the core product.** Do not treat `buy()` / `sell()` as instant market orders.

| Expectation | Reality |
|-------------|---------|
| Immediate fill at bid/ask | **Wrong** — first phase is usually **passive** (join bid on buy, join ask on sell) |
| Returns in milliseconds | **Wrong** — calls **block** for preset duration (~7 min `default`, ~1 min `fast`) |
| Market order API | **Wrong** — only limit orders; aggression escalates across phases |

### Presets (`cryoexecute/presets.py`)

Configure via `execute.toml`:

```toml
[execution]
preset = "default"   # recommended for production
```

| Preset | Sequence | ~Duration |
|--------|----------|-----------|
| `default` | passive 2m → fair 2m → aggressive 3m | 7 min |
| `patient` | passive 3m → fair 2m → aggressive 2m | 7 min |
| `fast` | aggressive 1m only | 1 min |

- **`preset` wins** over `[[phases]]` when both are set.
- Max **3 phases** per side (`config.py` enforces).
- Live tests use `fast` intentionally; production examples should use `default` or `patient`.
- When writing integrations, tests, or UI: account for **multi-minute blocking** and possible **zero fill during early passive phases**.

### Implementation map

| Concern | File(s) |
|---------|---------|
| Preset definitions | `presets.py` |
| Phase config / validation | `execution/profiles.py`, `config.py` |
| Phase loop + repricing | `execution/fill_manager.py`, `executor.py` |
| Price from orderbook | `execution/pricing.py` |

## Rules

- All new code, tests, and config belong inside this directory.
- Run unit tests: `cd CryoExecute && .venv/bin/python -m pytest tests/ -m "not live" -v`
- Run live Coincall tests: `.venv/bin/python -m pytest tests/live/test_coincall_live.py -m live -v`
- Python 3.9+ — use `Optional[X]`, not `X | None`.
- Public API: `DeribitExecutor`, `CoincallExecutor`, `executor_from_config`, `load_config`, `ExecuteConfig`, `ExecutionResult` via `cryoexecute/__init__.py`.
- Max **3 phases** per side — enforce in `config.py`.
- Keep the one-file config principle (`execute.toml`).
- **Defaults:** `execute.example.toml` targets Coincall production with `preset = "default"`; config infers `deribit` when legacy `client_id`/`client_secret` are set without `exchange`.
- **Do not** add market-order modes or remove phase escalation without explicit user request — it would change the product contract.

## Where to edit

| Task | File(s) |
|------|---------|
| Add preset | `presets.py`, `execute.example.toml`, `tests/test_config.py` |
| Polling / timeout | `executor.py`, `[execution]` in TOML |
| New pricing mode | `execution/pricing.py`, `PhaseConfig._ALLOWED_PRICING` |
| Deribit API mapping | `exchanges/deribit/executor.py` |
| Coincall API mapping | `exchanges/coincall/executor.py`, `market_data.py`, `auth.py` |
| New config knob | `config.py`, `execute.example.toml`, tests |
| Named accounts | `accounts.toml`, `accounts.example.toml` |

## Repository

Standalone git repository at the workspace root (`CryoExecute/`). Install with `pip install -e ".[dev]"` from that directory.

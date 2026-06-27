# CryoExecute — Instructions for AI coding agents

This is a fully self-contained, standalone repository with no CryoTrader dependencies.

## Scope

- **In scope:** single-leg Deribit BTC/ETH options, limit orders, phased repricing, `execute.toml` config.
- **Out of scope:** Coincall, RFQ/block trades, multi-leg spreads, strategy logic, backtesting, lifecycle state machines.

## Rules


- All new code, tests, and config belong inside this directory.
- Run tests: `cd CryoExecute && .venv/bin/python -m pytest tests/ -v`
- Python 3.9+ — use `Optional[X]`, not `X | None`.
- Public API: `DeribitExecutor`, `load_config`, `ExecuteConfig`, `ExecutionResult` only via `cryoexecute/__init__.py`.
- Max **3 phases** per side — enforce in `config.py`.
- Keep the one-file config principle (`execute.toml`).

## Where to edit

| Task | File(s) |
|------|---------|
| Add preset | `presets.py`, `execute.example.toml`, `tests/test_config.py` |
| Polling / timeout | `executor.py`, `[execution]` in TOML |
| New pricing mode | `execution/pricing.py`, `PhaseConfig._ALLOWED_PRICING` |
| Deribit API mapping | `exchanges/deribit/executor.py` |
| New config knob | `config.py`, `execute.example.toml`, tests |

## Repository

Standalone git repository at the workspace root (`CryoExecute/`). Install with `pip install -e ".[dev]"` from that directory.

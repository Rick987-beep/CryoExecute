# CryoExecute — Instructions for AI coding agents

This is a fully self-contained, standalone repository with no CryoTrader dependencies.

## Scope

- **In scope:** single-leg Deribit and Coincall BTC/ETH **options, perpetuals, and (Deribit) dated futures**; limit orders with phased repricing; `preset = "market"` for futures/perps only; `execute.toml` config; `close()` / `get_positions()`.
- **Out of scope:** RFQ/block trades, multi-leg spreads, strategy logic, backtesting, lifecycle state machines.

## Phased execution and presets (read this first)

**Options and perps/futures use different schedules.** Do not mix them up.

| Expectation | Reality |
|-------------|---------|
| Immediate fill at bid/ask | **Wrong for limit presets** — first phase is usually **passive** |
| Same timing for options and perps | **Wrong** — options use `default`/`fast`/`patient`; perps/futures use `perp_default`/`perp_fast`/`market` |
| Returns in milliseconds | **Wrong for limit presets** — calls **block** for the preset duration |

### Presets (`cryoexecute/presets.py`)

```toml
[execution]
preset = "default"         # options (~7 min)
# preset = "perp_default"  # perps/futures (~3 min)
# preset = "market"        # perps/futures market order (~30 s)
```

| Preset | Product | Sequence | ~Duration |
|--------|---------|----------|-----------|
| `default` | options | passive 2m → fair 2m → aggressive 3m (2% buffer) | 7 min |
| `patient` | options (illiquid) | passive 3m → fair 2m → aggressive 2m | 7 min |
| `fast` | options | aggressive 1m (2% buffer) | 1 min |
| `perp_default` | perps / futures | passive 1m → fair 1m → aggressive 1m (0.5% buffer, reprice 10s) | 3 min |
| `perp_fast` | perps / futures | aggressive 1m (0.5% buffer, reprice 10s) | 1 min |
| `market` | perps / futures | single market order | ~30 s |

- **`perp_default` / `perp_fast` / `market`** are refused on option symbols.
- **`preset` wins** over `[[phases]]` when both are set.
- Max **3 phases** per side (`config.py` enforces).
- Public qty is always **base coin** (0.1 = 0.1 BTC). Deribit inverse converts to USD notional internally.

### Implementation map

| Concern | File(s) |
|---------|---------|
| Kind detection / aliases | `instruments.py` |
| Base→exchange sizing | `sizing.py` |
| Preset definitions | `presets.py` |
| Phase config / validation | `execution/profiles.py`, `config.py` |
| Phase loop + market path | `execution/fill_manager.py`, `executor.py` |
| Price from orderbook | `execution/pricing.py` |
| Deribit futures/options | `exchanges/deribit/*` |
| Coincall futures/options | `exchanges/coincall/*` |

## Rules

- All new code, tests, and config belong inside this directory.
- Run unit tests: `.venv/bin/python -m pytest tests/ -m "not live and not probe" -v`
- Run endpoint probes: `.venv/bin/python -m pytest tests/probe/ -m probe -v`
- Run live Coincall tests: `.venv/bin/python -m pytest tests/live/test_coincall_live.py -m live -v`
- Run live Deribit perp roundtrips: `.venv/bin/python -m pytest tests/live/test_deribit_perp_live.py -m live -v`
- Python 3.9+ — use `Optional[X]`, not `X | None`.
- Public API: `DeribitExecutor`, `CoincallExecutor`, `executor_from_config`, `load_config`, `ExecuteConfig`, `ExecutionResult` via `cryoexecute/__init__.py`.
- Max **3 phases** per side — enforce in `config.py`.
- Keep the one-file config principle (`execute.toml`).
- **Defaults:** `execute.example.toml` targets Coincall production with `preset = "default"`; config infers `deribit` when legacy `client_id`/`client_secret` are set without `exchange`.
- Do **not** enable `preset = "market"` for options; do **not** remove phased limit escalation for options without an explicit user request.

## Where to edit

| Task | File(s) |
|------|---------|
| Add preset | `presets.py`, `execute.example.toml`, `tests/test_config.py` |
| Polling / timeout | `executor.py`, `[execution]` in TOML |
| New pricing mode | `execution/pricing.py`, `PhaseConfig._ALLOWED_PRICING` |
| Deribit API mapping | `exchanges/deribit/executor.py`, `market_data.py`, `account.py` |
| Coincall API mapping | `exchanges/coincall/executor.py`, `market_data.py`, `auth.py`, `account.py` |
| Instrument / sizing | `instruments.py`, `sizing.py` |
| New config knob | `config.py`, `execute.example.toml`, `execute.deribit-perp.example.toml`, tests |
| Perp / futures presets | `presets.py`, README, AGENTS.md |
| Named accounts | `accounts.toml`, `accounts.example.toml` |

## Repository

Standalone git repository at the workspace root (`CryoExecute/`). Install with `pip install -e ".[dev]"` from that directory.

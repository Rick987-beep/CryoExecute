# Changelog

All notable changes to CryoExecute are documented in this file.

## [0.3.0] — 2026-07-16

### Added

- **Perpetuals and dated futures** alongside options on Deribit and Coincall.
- Derivative execution presets (separate from option schedules):
  - `perp_default` — passive 1m → fair 1m → aggressive 1m (0.5% buffer, reprice every 10s, ~3 min)
  - `perp_fast` — aggressive 1m (0.5% buffer, reprice every 10s, ~1 min)
  - `market` — single market order (~30 s); refused on option symbols
- Public `qty` in **base coin** for derivatives; Deribit inverse converts to USD notional.
- `ex.close(symbol)`, `ex.get_positions()`, `ex.get_position(symbol)` (Deribit).
- Instrument helpers (`cryoexecute/instruments.py`) and sizing (`cryoexecute/sizing.py`).
- Coincall futures REST routing (`/open/futures/...`); Deribit futures-aware tick/qty snap.
- Probe tests (`tests/probe/`) and Deribit testnet live perp roundtrips (`tests/live/test_deribit_perp_live.py`).

### Changed

- Package version `0.2.0` → `0.3.0`.
- Option presets `default` / `fast` / `patient` **unchanged** (still ~7 min / ~1 min / ~7 min).
- FillManager snapshot builder tolerates missing/`None` `_mark_btc` (USD futures books).

### Compatibility

- Existing option configs and `preset = "default"|"fast"|"patient"` behaviour unchanged.
- Derivative-only presets raise `ValueError` if used on option symbols.

## [0.2.0] — 2026-07-09

### Added

- `CoincallExecutor` for single-leg Coincall option execution (USD-denominated prices).
- `cryoexecute/exchanges/coincall/` adapters (auth, market data, order execution).
- `account.exchange` (`deribit` | `coincall`), `account.name`, and `accounts.toml` registry.
- `ExecutionResult.avg_price`, `price_currency`, `fee`, `fee_currency` for exchange-agnostic callers.
- `executor_from_config()` helper and live tests for `coincall-main`.
- Example configs: `execute.coincall-main.example.toml`, `execute.coincall-sub.example.toml`.

### Changed

- Package version `0.1.0` → `0.2.0`.
- **Default exchange is Coincall production** in `execute.example.toml` and config defaults.
- CLI JSON output includes `avg_price` and `price_currency` alongside `avg_price_btc`.

### Compatibility

- Legacy Deribit `execute.toml` files with `client_id` / `client_secret` (no `exchange` field) still infer `deribit`.
- `DeribitExecutor` API unchanged; `avg_price_btc` and `fee_btc` remain populated on Deribit fills.

## [0.1.0] — initial release

- `DeribitExecutor` with phased limit-order execution via `execute.toml`.

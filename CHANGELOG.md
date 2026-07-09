# Changelog

All notable changes to CryoExecute are documented in this file.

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

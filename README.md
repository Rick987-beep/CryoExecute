# CryoExecute

Execute single-leg Deribit or Coincall trades — **options, perpetuals, and (Deribit) dated futures** — with one command. No exchange API code, no manual repricing.

You pick the contract and quantity. For **options**, CryoExecute places **limit orders** and walks them through **1–3 execution phases** (passive → fair → aggressive), repricing as the book moves. For **perpetuals / futures**, use separate faster schedules (`perp_default`, `perp_fast`) or `market` for an immediate fill. A `buy()` / `sell()` / `close()` call **blocks** until filled or phases expire.

**Version 0.3.0** adds perpetuals and futures alongside options. Coincall remains the default exchange in `execute.example.toml`; Deribit is fully supported (including testnet perps).

> **Important — two product families, two schedules.** Options use `default` / `fast` / `patient` (~7 min / ~1 min). Perps and dated futures use `perp_default` / `perp_fast` / `market` (~3 min / ~1 min / ~30 s). Do not reuse option presets when you want the faster derivative timing. With limit presets, phase 1 is usually **passive** (join the bid when buying) — not an instant fill at the ask.

---

## Upgrading from 0.2.x

- Option `default` / `fast` / `patient` schedules are **unchanged**.
- For perps/futures, set `preset = "perp_default"`, `"perp_fast"`, or `"market"` (refused on option symbols).
- Public `qty` for derivatives is always in **base coin** (e.g. `0.1` = 0.1 BTC). Deribit inverse perps convert to USD notional internally.
- New helpers: `ex.close(symbol)`, `ex.get_positions()`, `ex.get_position(symbol)` (Deribit).

See [CHANGELOG.md](CHANGELOG.md).

## Upgrading from 0.1.x

**Deribit users** with an existing `execute.toml` that sets `client_id` / `client_secret` (and no `exchange` field) are unchanged — config still infers `exchange = "deribit"`.

If you copy the new `execute.example.toml`, set `exchange = "deribit"` and use Deribit credentials, or keep your old file.

**Defaults** in `execute.example.toml`: Coincall production (`exchange = "coincall"`). Paste API keys into `.env` only.

---

## Table of contents

1. [What this is (and is not)](#what-this-is-and-is-not)
2. [Core feature: phased execution and presets](#core-feature-phased-execution-and-presets)
3. [Prerequisites](#prerequisites)
4. [Installation](#installation)
5. [Your first trade](#your-first-trade)
6. [Coincall instrument names](#coincall-instrument-names)
7. [Deribit instrument names](#deribit-instrument-names)
8. [Perpetuals and futures](#perpetuals-and-futures)
9. [Buy, sell, close, and reduce-only](#buy-sell-close-and-reduce-only)
10. [Configuration](#configuration)
11. [How execution works](#how-execution-works)
12. [Execution phases](#execution-phases)
13. [Pricing modes](#pricing-modes)
14. [Requoting (repricing)](#requoting-repricing)
15. [Built-in presets](#built-in-presets)
16. [Python API](#python-api)
17. [Command-line interface](#command-line-interface)
18. [Results and status codes](#results-and-status-codes)
19. [Errors and exceptions](#errors-and-exceptions)
20. [Examples](#examples)
21. [Logs and troubleshooting](#logs-and-troubleshooting)
22. [Limitations](#limitations)

---

## What this is (and is not)

**CryoExecute is an execution layer.** It connects to Deribit or Coincall, places orders for **one instrument at a time** (option, perpetual, or dated future), manages fills through timed phases (or a market order on derivatives), and reports back.

| It does | It does not |
|---------|-------------|
| Buy or sell one option, perp, or (Deribit) dated future by symbol | Pick strikes or expiries for you |
| Walk through 1–3 **phased** limit orders (passive → fair → aggressive) | Run a trading strategy or signals |
| Market-order open/close for **perps/futures** via `preset = "market"` | Market orders for **options** |
| Reprice unfilled limit orders as the book moves | Handle multi-leg spreads atomically |
| Block until fill or phase timeout (~30 s–7 min depending on preset) | RFQ / block trades |
| `close()` / `get_positions()` for inventory helpers | Full portfolio / risk management |

All runtime settings — API credentials, **preset or custom phases**, polling — live in a **single file**: `execute.toml`.

---

## Core feature: phased execution and presets

**Phased limit-order execution** is the core behaviour for options (and for derivative *limits*). Every `buy()` and `sell()` runs an ordered sequence of phases from `execute.toml`. Each limit phase posts a price from the live orderbook, waits for fills, reprices on a timer, then escalates if quantity remains.

**Options and perps/futures use different named schedules** — same idea, different clocks and buffers.

### Built-in presets (recommended)

```toml
[execution]
preset = "default"         # options (~7 min)
# preset = "perp_default"  # perps / futures limits (~3 min)
# preset = "market"        # perps / futures market (~30 s)
```

#### Options

| Preset | Phase sequence | ~Wall-clock | Notes |
|--------|----------------|-------------|-------|
| **`default`** | passive 2m → fair 2m → aggressive 3m | **~7 min** | 2% aggressive buffer; reprice 60s / 30s / 30s |
| **`patient`** | passive 3m → fair 2m → aggressive 2m | **~7 min** | Illiquid strikes |
| **`fast`** | aggressive 1m only | **~1 min** | 2% buffer; reprice every 15s |

#### Perpetuals / dated futures

| Preset | Phase sequence | ~Wall-clock | Notes |
|--------|----------------|-------------|-------|
| **`perp_default`** | passive 1m → fair 1m → aggressive 1m | **~3 min** | **0.5%** buffer; reprice every **10s** |
| **`perp_fast`** | aggressive 1m only | **~1 min** | **0.5%** buffer; reprice every **10s** |
| **`market`** | single market order | **~30 s** | No limit pricing; refused on options |

Preset definitions: `cryoexecute/presets.py`. When `preset` is set, any `[[phases]]` blocks are **ignored**. Derivative-only presets (`perp_default`, `perp_fast`, `market`) raise if used on an option symbol.

### What to expect on the first phase

With **`default`**, **`patient`**, or **`perp_default`**, phase 1 is **`passive`**:

- **Buy:** limit at the **bid** (join buyers — do **not** lift the ask).
- **Sell:** limit at the **ask** (join sellers — do **not** hit the bid).

The order may sit unfilled for the full phase. That is intentional. Later phases escalate (`fair`, then `aggressive`). **`fast`** / **`perp_fast`** skip straight to aggressive. **`market`** fills immediately at the exchange market price (derivatives only).

### Blocking behaviour

`buy()`, `sell()`, and `close()` are **synchronous and blocking**. Your process waits until the order fully fills, all phases exhaust, or an unrecoverable error occurs.

Plan timeouts around preset duration: option `default` ~7 min, `perp_default` ~3 min, `market` ~30 s. Live option tests often use `fast`; perp roundtrips often use `market`.

---

## Prerequisites

1. **Python 3.9 or newer**
2. **A Coincall or Deribit account** with API access and trade permissions
   - **Coincall** (default): production keys at [coincall.com](https://www.coincall.com)
   - **Deribit**: [testnet](https://test.deribit.com) for paper trading or [production](https://www.deribit.com) for live
3. **API credentials** in `.env` (see [Installation](#installation))
4. **The instrument symbol** you want to trade (option, perp, or dated future)
5. **Sufficient margin** on the account for the order

Start small until you are comfortable with symbols and **phase timing** (option `default` ~7 min; `perp_default` ~3 min; `market` ~30 s).

---

## Installation

```bash
cd CryoExecute

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

pip install -e ".[dev]"              # installs CryoExecute + test tools
```

Copy the example config and credentials template:

```bash
cp execute.example.toml execute.toml
cp .env.example .env
```

Paste your **Coincall production** API key and secret into `.env` (`COINCALL_API_KEY_PROD`, `COINCALL_API_SECRET_PROD`). No other config changes needed for the default setup.

For Deribit, see the commented `[account]` block in `execute.example.toml`.

Verify the install:

```bash
python -m pytest tests/ -m "not live" -v
cryoexecute --help
```

---

## Your first trade

### 1. Configure credentials

In `.env`:

```env
COINCALL_API_KEY_PROD=your_api_key
COINCALL_API_SECRET_PROD=your_api_secret
```

`execute.toml` (from `execute.example.toml`) is already set for Coincall production:

```toml
[account]
exchange     = "coincall"
environment  = "production"
api_key      = "${COINCALL_API_KEY_PROD}"
api_secret   = "${COINCALL_API_SECRET_PROD}"

[execution]
preset = "default"    # options: passive → fair → aggressive (~7 min); perps: use perp_default / market
```

Use `preset = "fast"` only for quick **option** smoke tests (~1 min). For perps, prefer `perp_fast` or `market`.

### 2. Find an instrument name

Coincall symbols use the `BTCUSD-` prefix, e.g. `BTCUSD-10JUL26-63000-C`. Minimum quantity is **0.01**.

On Deribit, each option has a unique string like `BTC-28MAR26-95000-P`. See [Deribit instrument names](#deribit-instrument-names).

You can copy the name from the Deribit web UI (instrument detail) or from the API.

### 3. Execute

**Python:**

```python
from cryoexecute import executor_from_config, load_config

cfg = load_config("execute.toml")
ex = executor_from_config(cfg)   # CoincallExecutor or DeribitExecutor from config
result = ex.buy("BTCUSD-10JUL26-63000-C", qty=0.01)

if result.success:
    print(f"Filled {result.filled_qty} @ {result.avg_price} {result.price_currency}")
else:
    print(f"Failed: {result.status} — {result.error}")
```

**CLI:**

```bash
cryoexecute --config execute.toml buy BTCUSD-10JUL26-63000-C 0.01
```

The call **blocks** until the order fills, all phases expire, or an unrecoverable error occurs. Duration is driven by your **preset** (not instant):

| Preset | Typical wall-clock |
|--------|-------------------|
| `default` | ~7 minutes (options; passive first — may not fill for 2+ min) |
| `patient` | ~7 minutes (illiquid options) |
| `fast` | ~1 minute (options aggressive limit) |
| `perp_default` | ~3 minutes (perps/futures) |
| `perp_fast` | ~1 minute (perps/futures) |
| `market` | ~30 seconds (perps/futures only) |
| `fast` | ~1 minute (aggressive only) |

If the call returns quickly with `failed` and zero fill, check the symbol and book — not the preset timing.

---

## Coincall instrument names

Coincall option symbols follow this pattern:

```
BTCUSD-10JUL26-63000-C
│      │       │      └── C = Call, P = Put
│      │       └── Strike price in USD (63,000)
│      └── Expiry date (10 July 2026)
└── Underlying (BTCUSD)
```

| Part | Example | Meaning |
|------|---------|---------|
| Underlying | `BTCUSD` | Bitcoin options |
| Expiry | `10JUL26` | Expiration: day + month + 2-digit year |
| Strike | `63000` | Strike in USD |
| Type | `C` or `P` | Call or put |

**Quantity:** minimum **0.01** contracts.

**Prices:** Coincall quotes option premiums in **USD**. Use `result.avg_price` and `result.price_currency == "USD"`. Perpetuals use the same USD quote currency; see [Perpetuals and futures](#perpetuals-and-futures) (`BTCUSD` / `BTC-PERP`).

---

## Deribit instrument names

Deribit option symbols follow a fixed pattern:

```
BTC-28MAR26-100000-C
│    │       │       └── C = Call, P = Put
│    │       └── Strike price in USD (100,000)
│    └── Expiry date (28 March 2026)
└── Underlying (BTC or ETH)
```

| Part | Example | Meaning |
|------|---------|---------|
| Underlying | `BTC` | Bitcoin options (also `ETH`) |
| Expiry | `28MAR26` | Expiration date: day + month + 2-digit year |
| Strike | `100000` | Strike in USD |
| Type | `C` or `P` | Call or put |

**More examples:**

| Symbol | Description |
|--------|-------------|
| `BTC-27JUN26-80000-P` | BTC put, strike 80k, expires 27 Jun 2026 |
| `BTC-14MAR26-100000-C` | BTC call, strike 100k, expires 14 Mar 2026 |
| `ETH-25DEC26-4000-C` | ETH call, strike 4000 |

**Quantity:** Deribit options trade in **contracts**. Minimum size is **0.1** contracts. CryoExecute passes your `qty` through to Deribit (rounded to 0.1 increments).

**Prices and fees:** Deribit quotes option premiums in **BTC**, not USD. Option fills populate `avg_price_btc` / `fee_btc`. Inverse futures/perps quote in **USD** (`price_currency = "USD"`). Linear USDC instruments use USDC quotes (reported as USD-compatible numerics with `price_currency` from the fill).

---

## Perpetuals and futures

CryoExecute treats perps and dated futures as first-class instruments alongside options. Use **derivative presets** (`perp_default`, `perp_fast`, `market`) — not option `default` / `fast` — when you want the faster schedule.

### Quantity (always base coin)

Public API `qty` is always in **base coin**, regardless of venue quirks:

| Venue / product | Example symbol | `qty=0.1` means | Exchange amount |
|-----------------|----------------|-----------------|-----------------|
| Deribit inverse perp | `BTC-PERPETUAL` | 0.1 BTC | ~USD notional (`0.1 × mark`, snapped to $10) |
| Deribit linear perp | `BTC_USDC-PERPETUAL` | 0.1 BTC | 0.1 BTC |
| Deribit dated inverse | `BTC-25DEC26` | 0.1 BTC | USD notional (same model as inverse perp) |
| Coincall linear perp | `BTCUSD` or `BTC-PERP` | 0.1 BTC | 0.1 BTC |
| Options (either venue) | `BTC-…-C` / `BTCUSD-…-C` | contracts | contracts (unchanged) |

### Symbols

**Deribit**

| Kind | Pattern | Example |
|------|---------|---------|
| Inverse perpetual | `{BTC\|ETH}-PERPETUAL` | `BTC-PERPETUAL` |
| Linear perpetual | `{BTC\|ETH}_USDC-PERPETUAL` | `BTC_USDC-PERPETUAL` |
| Dated inverse future | `{BTC\|ETH}-{DMMMYY}` | `BTC-25DEC26` |
| Dated linear future | `{BTC\|ETH}_USDC-{DMMMYY}` | `BTC_USDC-25DEC26` |

**Coincall** — linear USDⓈ perps only (no dated futures in the public API):

| API symbol | Alias accepted |
|------------|----------------|
| `BTCUSD` | `BTC-PERP` |
| `ETHUSD` | `ETH-PERP` |

### Open / close example (Deribit testnet)

```toml
[account]
exchange      = "deribit"
environment   = "testnet"
client_id     = "${DERIBIT_CLIENT_ID_TEST}"
client_secret = "${DERIBIT_CLIENT_SECRET_TEST}"

[execution]
preset = "market"          # or "perp_default" for phased limits (~3 min)
poll_interval_sec = 2.0
```

```python
from cryoexecute import DeribitExecutor
import time

ex = DeribitExecutor.from_config_file("execute.toml")

# Open ~0.1 BTC long perpetual
r1 = ex.buy("BTC-PERPETUAL", 0.1)
assert r1.success, r1.error

time.sleep(3)

# Flatten (reads position size; reduce-only)
r2 = ex.close("BTC-PERPETUAL")
assert r2.success, r2.error

print(ex.get_positions())  # should be empty for this symbol
```

With `preset = "perp_default"`, the same calls use passive → fair → aggressive limits (0.5% buffer, 10s requotes) instead of market orders.

### Coincall perpetual

```python
from cryoexecute import CoincallExecutor

ex = CoincallExecutor.from_config_file("execute.toml")  # preset = perp_default or market
r1 = ex.buy("BTCUSD", 0.1)       # or "BTC-PERP"
r2 = ex.close("BTCUSD")
```

---

## Buy, sell, close, and reduce-only

| Action | Method | Typical use |
|--------|--------|-------------|
| Buy | `ex.buy(symbol, qty)` | Open / increase a long |
| Sell | `ex.sell(symbol, qty)` | Open / increase a short |
| Sell reduce-only | `ex.sell(symbol, qty, reduce_only=True)` | Close part of a long |
| Close | `ex.close(symbol)` or `ex.close(symbol, qty=…)` | Flatten (or partially reduce) using position size |
| Positions | `ex.get_positions()` / `ex.get_position(symbol)` | Inventory helpers |

**reduce-only** tells the exchange the order may only **reduce** an open position. `close()` always uses reduce-only and picks the opposite side from the open position.

Default for sells is controlled in config:

```toml
[execution]
sell_reduce_only = false   # set true if your app mostly closes longs
```

When `reduce_only=True` (or `close()`), CryoExecute uses the **close phases** from your profile (same preset list for open and close unless you use custom `[[buy_phases]]` / `[[sell_phases]]`).

---

## Configuration

Everything goes in **`execute.toml`**. Secrets use `${ENV_VAR}` placeholders expanded from `.env` in the same directory.

### Full example (Coincall production — default)

```toml
[account]
exchange     = "coincall"
environment  = "production"
api_key      = "${COINCALL_API_KEY_PROD}"
api_secret   = "${COINCALL_API_SECRET_PROD}"

[execution]
poll_interval_sec  = 2.0
cancel_on_timeout  = true
sell_reduce_only   = false
preset = "default"                           # options; use perp_default / market for perps

[logging]
level = "INFO"
```

### Full example (Deribit testnet — perpetual)

```toml
[account]
exchange      = "deribit"
environment   = "testnet"
client_id     = "${DERIBIT_CLIENT_ID_TEST}"
client_secret = "${DERIBIT_CLIENT_SECRET_TEST}"

[execution]
poll_interval_sec  = 2.0
cancel_on_timeout  = true
preset = "perp_default"                      # or "market" / "perp_fast"
```

### Full example (Deribit testnet — options via custom phases)

```toml
[account]
exchange      = "deribit"
environment   = "testnet"
client_id     = "${DERIBIT_CLIENT_ID_TEST}"
client_secret = "${DERIBIT_CLIENT_SECRET_TEST}"

[execution]
poll_interval_sec  = 2.0
cancel_on_timeout  = true
sell_reduce_only   = false

[[phases]]
pricing = "passive"
duration_sec = 120
reprice_interval_sec = 60

[[phases]]
pricing = "fair"
duration_sec = 120
fair_aggression = 0.0
reprice_interval_sec = 30

[[phases]]
pricing = "aggressive"
duration_sec = 180
buffer_pct = 2.0
reprice_interval_sec = 30
```

### Section reference

| Section | Purpose |
|---------|---------|
| `[account]` | Exchange (`coincall` default, or `deribit`), environment, credentials |
| `[execution]` | Polling, cleanup, sell default, **`preset`** (`default` \| `fast` \| `patient` \| `perp_default` \| `perp_fast` \| `market`) |
| `[logging]` | Log verbosity |
| `[[phases]]` | Shared phases for buy and sell (1–3 entries) |
| `[[buy_phases]]` | Optional buy-only phases (overrides `[[phases]]` for buys) |
| `[[sell_phases]]` | Optional sell-only phases (overrides `[[phases]]` for sells) |

**Rules:**

- Prefer **`execution.preset`** for standard behaviour. Options: `default` / `fast` / `patient`. Perps/futures: `perp_default` / `perp_fast` / `market`. Custom `[[phases]]` only when you need non-standard timing.
- Use **`execution.preset`** *or* **`[[phases]]`**, not both (preset wins if both are set).
- Maximum **3 phases** per side.
- **`buy()` / `sell()` block** for the sum of phase durations (~7 min for option `default`, ~3 min for `perp_default`, ~1 min for `fast`/`perp_fast`).
- Production Coincall: `environment = "production"` and `COINCALL_API_KEY_PROD` / `COINCALL_API_SECRET_PROD` in `.env`.
- Production Deribit: `exchange = "deribit"`, `environment = "production"`, and `${DERIBIT_CLIENT_ID_PROD}` / `${DERIBIT_CLIENT_SECRET_PROD}` in `.env`.

**Security:** Add `execute.toml` and `.env` to `.gitignore`. Never commit live API secrets.

### Coincall accounts (named)

Optional `account.name` resolves credentials via `accounts.toml` (see `accounts.example.toml`):

```toml
[account]
name = "coincall-main"
exchange = "coincall"
environment = "production"
```

Subaccount: `name = "coincall-sub"` with `COINCALL_API_KEY_PRODSUB` in `.env`.

---

## How execution works

When you call `buy()` or `sell()`, CryoExecute runs a loop:

```
You: buy("BTC-28MAR26-100000-C", 0.5)
         │
         ▼
   Read live orderbook ──► Compute limit price (phase 1 pricing mode)
         │
         ▼
   Place limit order on Deribit
         │
         ▼
   Poll every poll_interval_sec ──► Filled? ──yes──► Return result
         │                              │
         no                             │
         ▼                              │
   Reprice interval elapsed? ──yes──► Cancel & replace at new price
         │                              │
         no                             │
         ▼                              │
   Phase duration elapsed? ──yes──► Advance to next phase (more aggressive)
         │                              │
         no                             │
         └──────────────────────────────┘
         │
         ▼ (all phases exhausted)
   Cancel resting orders (if cancel_on_timeout)
         │
         ▼
   Return failed / partial result
```

You write one line of code; the package handles order placement, fill tracking, repricing, and phase transitions.

---

## Execution phases

An **execution phase** is a timed window with a **pricing strategy** (or a single market order when `mode = "market"`). Phases run **in order**.

**Option `default` (recommended for options):**

| Phase | Duration | Buy behaviour | Fill expectation |
|-------|----------|---------------|------------------|
| 1 — Passive | 2 min | Limit at **bid** | Often **no fill** — waits for a seller to hit you |
| 2 — Fair | 2 min | Slide from fair toward ask | More likely; modestly worse price |
| 3 — Aggressive | 3 min | Ask × (1 + **2%** buffer) | Prioritises fill |

**Perp `perp_default` (recommended for perps/futures limits):**

| Phase | Duration | Buy behaviour | Notes |
|-------|----------|---------------|-------|
| 1 — Passive | 1 min | Limit at **bid** | Requote every **10s** |
| 2 — Fair | 1 min | Fair slide | Requote every **10s** |
| 3 — Aggressive | 1 min | Ask × (1 + **0.5%** buffer) | Tighter than options |

Total wall-clock ≈ **sum of phase durations** plus a short grace period (~15 s) for exchange reporting lag.

**Why separate schedules?** Option books are slower and wider; perpetual books are faster and tighter. Reusing a 7-minute option schedule on a liquid perp leaves size resting longer than needed. Reusing a 3-minute perp schedule on an illiquid option may undershoot fill quality — use `patient` there instead.

Configure custom phases in TOML (1–3 entries) when presets are not enough — or pick a [built-in preset](#built-in-presets).

---

## Pricing modes

Each phase uses one **pricing** mode to turn the live orderbook into a limit price.

| Mode | Buy behaviour | Sell behaviour | When to use |
|------|---------------|----------------|-------------|
| `passive` | Bid price (join buyers) | Ask price (join sellers) | Best price; may not fill quickly |
| `fair` | Slide from fair toward ask | Slide from fair toward bid | Controlled aggression (`fair_aggression` 0.0–1.0) |
| `mid` | Midpoint of bid and ask | Midpoint | Balanced |
| `top_of_book` | Lift the ask | Hit the bid | Faster fill than passive |
| `aggressive` | Ask × (1 + buffer%) | Bid ÷ (1 + buffer%) | Prioritise fill; `buffer_pct` default 2.0 |
| `mark` | Mark price | Mark price | Reference / thin markets |

**Phase-specific fields:**

| Field | Applies to | Default | Description |
|-------|------------|---------|-------------|
| `duration_sec` | All | 30 | How long this phase runs (minimum 10) |
| `reprice_interval_sec` | All | same as duration | How often to refresh the limit price |
| `buffer_pct` | `aggressive` | 2.0 | Percentage beyond best bid/ask |
| `fair_aggression` | `fair` | 0.0 | 0 = at fair; 1 = full slide toward aggressive side |

---

## Requoting (repricing)

**Requoting** means: your limit order is still open, the market moved, so the package **cancels the old order and places a new one** at an updated price.

This happens automatically when:

1. **`reprice_interval_sec`** elapses within a phase, and the order is not fully filled yet.
2. The phase **advances** — remaining quantity is re-priced under the new phase’s pricing mode.

Requoting is safe: the order manager polls the exchange before and after each cancel to capture any fills that landed during the transition, so quantity is not double-filled.

You do not call requote yourself. Tune behaviour with `reprice_interval_sec` (how sticky your price is) and phase `duration_sec` (how long before escalation).

**Example:** Phase 1 is passive with `duration_sec = 120` and `reprice_interval_sec = 60`. The order rests at the bid. Every 60 seconds, if still unfilled, the price updates to the current bid. After 120 seconds total, phase 2 starts with a new pricing mode.

---

## Built-in presets

See the tables under [Core feature: phased execution and presets](#core-feature-phased-execution-and-presets). Summary:

| Family | Presets | Typical use |
|--------|---------|-------------|
| Options | `default`, `patient`, `fast` | Maker-friendly → urgent option limits |
| Perps / futures | `perp_default`, `perp_fast`, `market` | Faster limits or immediate market |

```toml
[execution]
preset = "default"         # options
# preset = "perp_default"  # perps / dated futures
```

When `preset` is set, any `[[phases]]` in the file are **ignored**. Derivative-only presets are refused on option symbols.

Public `qty` for derivatives is always in **base coin** (0.1 = 0.1 BTC). Deribit inverse converts to USD notional internally.

---

## Python API

### Load config and create executor

```python
from cryoexecute import executor_from_config, load_config

# Recommended — picks Coincall or Deribit from execute.toml
cfg = load_config("execute.toml")
ex = executor_from_config(cfg)

# Or exchange-specific:
from cryoexecute import CoincallExecutor, DeribitExecutor
ex = CoincallExecutor.from_config_file("execute.toml")
```

### Execute trades

```python
# Options
result = ex.buy("BTC-28MAR26-100000-C", qty=0.5)
result = ex.sell("BTC-28MAR26-100000-C", qty=0.5, reduce_only=True)

# Perpetuals (qty in BTC)
result = ex.buy("BTC-PERPETUAL", qty=0.1)
result = ex.close("BTC-PERPETUAL")          # flatten
positions = ex.get_positions()
```

### Inspect results

```python
result.success          # True only when status == "filled"
result.status           # "filled" | "failed" | "partial" | "refused"
result.symbol
result.side             # "buy" | "sell"
result.requested_qty    # user-facing qty (base coin / contracts)
result.filled_qty       # filled in the same unit as requested_qty when possible
result.avg_price_btc    # Deribit option fills (BTC); often None on perps/Coincall
result.fee_btc          # Deribit option fees in BTC
result.avg_price        # fill price in native quote currency
result.price_currency   # "BTC" (Deribit options), "USD" (Coincall / inverse perps), …
result.fee
result.fee_currency
result.order_id
result.phases_total
result.elapsed_sec
result.error
```

---

## Command-line interface

```bash
cryoexecute --config execute.toml buy  <SYMBOL> <QTY>
cryoexecute --config execute.toml sell <SYMBOL> <QTY> [--reduce-only]
```

**Options:**

| Flag | Description |
|------|-------------|
| `--config`, `-c` | Path to `execute.toml` (default: `execute.toml`) |
| `--no-dotenv` | Skip loading `.env` from the config directory |
| `--reduce-only` | Sell flag: close existing long only |

**Output:** JSON printed to stdout.

**Exit codes:**

| Code | Meaning |
|------|---------|
| `0` | Full fill (`status == "filled"`) |
| `1` | Anything else (failed, partial, refused) |

Example output:

```json
{
  "status": "filled",
  "symbol": "BTCUSD-10JUL26-63000-C",
  "side": "buy",
  "requested_qty": 0.01,
  "filled_qty": 0.01,
  "avg_price_btc": null,
  "fee_btc": null,
  "avg_price": 211.35,
  "price_currency": "USD",
  "fee": null,
  "fee_currency": null,
  "order_id": "2075240276628213760",
  "elapsed_sec": 45.2,
  "error": null
}
```

---

## Results and status codes

Every `buy()` / `sell()` returns an **`ExecutionResult`**. The **`status`** field tells you what happened.

| Status | Meaning | `success` | Typical next step |
|--------|---------|-----------|-------------------|
| `filled` | Entire quantity filled | `True` | Done |
| `partial` | Some quantity filled, then phases exhausted | `False` | Check `filled_qty`; manually handle remainder |
| `failed` | No fill (or unrecoverable error) | `False` | Read `error`; adjust phases or symbol |
| `refused` | Could not place order (e.g. empty book, bad price) | `False` | Check symbol exists; market may be closed or illiquid |

**Partial fills** can occur when aggressive phases still leave quantity open but time runs out — for example, very large size in a thin market. The package cancels resting orders when `cancel_on_timeout = true`.

**Field notes:**

- `avg_price` + `price_currency` — preferred for exchange-agnostic code (since 0.2.0).
- `avg_price_btc` / `fee_btc` — populated on Deribit fills; `null` on Coincall.
- `phases_total` — how many phases were configured for this direction (buy vs close sell).
- `order_id` — exchange order ID of the active/final leg; useful for support tickets.

There are no numeric error codes in the result object — use `status` plus the `error` string. The CLI maps success to exit code 0/1 only.

---

## Errors and exceptions

Two layers: **exceptions before trading** vs **results after attempting execution**.

### Exceptions (before / during setup)

Raised when configuration or inputs are invalid. **No order is placed.**

| When | Exception | Example cause |
|------|-----------|---------------|
| `load_config()` | `ValueError` | Missing credentials, unknown preset, 4+ phases |
| `load_config()` | `FileNotFoundError` | `execute.toml` not found |
| `buy()` / `sell()` / `close()` | `ValueError` | `qty <= 0`; derivative preset used on an option |

```python
from cryoexecute import load_config

try:
    cfg = load_config("execute.toml")
except ValueError as e:
    print(f"Config problem: {e}")
```

### Execution failures (result object)

Exchange problems, timeouts, and phase exhaustion return an **`ExecutionResult`** with `status != "filled"`. These are normal return values, not exceptions.

```python
result = ex.buy("BTC-28MAR26-100000-C", 0.5)
if not result.success:
    print(result.status, result.error)
```

Common `error` messages:

| Message pattern | Likely cause |
|-----------------|--------------|
| `no valid price` / empty book | No liquidity; instrument halted or wrong symbol |
| `placement failed` | Insufficient margin, invalid qty, API rejection |
| Phase exhaustion (implicit) | `status=failed`, `filled_qty=0` after all phases |

Enable `level = "DEBUG"` in `[logging]` for detailed execution logs.

---

## Examples

### Open a long option — buy a put

```python
from cryoexecute import DeribitExecutor

ex = DeribitExecutor.from_config_file("execute.toml")  # preset = default|fast|patient
result = ex.buy("BTC-28MAR26-90000-P", qty=0.2)

print(f"{result.status}: filled {result.filled_qty}/{result.requested_qty}")
if result.avg_price_btc:
    print(f"Premium: {result.avg_price_btc:.6f} BTC")
```

### Close an option long — sell reduce-only

```python
result = ex.sell("BTC-28MAR26-90000-P", qty=0.2, reduce_only=True)
```

### Perpetual roundtrip (market)

```toml
[account]
exchange = "deribit"
environment = "testnet"
client_id = "${DERIBIT_CLIENT_ID_TEST}"
client_secret = "${DERIBIT_CLIENT_SECRET_TEST}"

[execution]
preset = "market"
```

```python
from cryoexecute import DeribitExecutor
import time

ex = DeribitExecutor.from_config_file("execute.toml")
open_res = ex.buy("BTC-PERPETUAL", 0.1)
print(open_res.status, open_res.filled_qty, open_res.avg_price, open_res.price_currency)
time.sleep(3)
close_res = ex.close("BTC-PERPETUAL")
print(close_res.status, close_res.filled_qty)
```

### Perpetual roundtrip (phased limits)

Same as above with `preset = "perp_default"` — open/close use passive → fair → aggressive (~3 min max each leg). On liquid books, passive often fills in seconds.

### Coincall perpetual

```python
from cryoexecute import CoincallExecutor

ex = CoincallExecutor.from_config_file("execute.toml")  # preset = perp_default|market
ex.buy("BTC-PERP", 0.1)
ex.close("BTCUSD")
```

### Quick option test with `fast` preset

```toml
[account]
exchange = "deribit"
environment = "testnet"
client_id = "${DERIBIT_CLIENT_ID_TEST}"
client_secret = "${DERIBIT_CLIENT_SECRET_TEST}"

[execution]
preset = "fast"
```

```bash
cryoexecute -c execute.toml buy BTC-28MAR26-95000-P 0.1
```

### Different behaviour for buy vs sell (custom phases)

Patient on entry, aggressive on exit — unset `preset` and use:

```toml
[[buy_phases]]
pricing = "passive"
duration_sec = 180
reprice_interval_sec = 60

[[buy_phases]]
pricing = "fair"
duration_sec = 120
fair_aggression = 0.5

[[sell_phases]]
pricing = "aggressive"
duration_sec = 60
buffer_pct = 2.0
reprice_interval_sec = 15
```

### Handle all outcomes in application code

```python
result = ex.buy("BTC-28MAR26-100000-C", qty=0.5)

if result.status == "filled":
    log_trade(result)
elif result.status == "partial":
    alert_ops(f"Partial fill {result.filled_qty}/{result.requested_qty}")
elif result.status == "refused":
    retry_later(f"Order refused: {result.error}")
else:
    log_failure(result.error)
```

---

## Logs and troubleshooting

### Log files

Order audit data is written under:

```
cryoexecute/logs/
  order_ledger.jsonl    # append-only order events
  active_orders.json    # snapshot of open orders
```

### Common issues

| Symptom | Check |
|---------|-------|
| `ValueError: client_id` | `.env` loaded? Variables match `${...}` in TOML? |
| Order open for minutes, no fill yet | **Expected** with option `default`/`patient` or `perp_default` phase 1 (passive). Wait for escalation or use `fast` / `perp_fast` / `market` |
| `refused` immediately | Symbol typo? Empty book? Wrong product for preset? |
| `failed` after long wait | Phases too passive; try `fast` / `perp_fast` / `market` or shorter early phases |
| `ValueError: preset=... only supported for perpetuals/futures` | Used `perp_*` or `market` on an option symbol |
| `Invalid params` from exchange | Coincall options: qty below 0.01; Deribit options: qty below 0.1; inverse perps: amount must be a contract multiple |
| Auth errors | Wrong environment (testnet key on production or vice versa) |

### Testnet vs production

| | Coincall testnet | Coincall production | Deribit testnet | Deribit production |
|---|------------------|---------------------|-----------------|-------------------|
| Config | `exchange = "coincall"`, `environment = "testnet"` | `environment = "production"` (default) | `exchange = "deribit"`, `environment = "testnet"` | `environment = "production"` |
| API host | betaapi.coincall.com | api.coincall.com | test.deribit.com | www.deribit.com |

Always verify `environment` and `exchange` match the API keys in `.env`.

---

## Limitations

- **Single leg only** — one symbol per `buy()` / `sell()` / `close()` call.
- **Options: limit phases only** — no market-order mode for options; use `default` / `fast` / `patient`.
- **Perps/futures:** limit schedules (`perp_default`, `perp_fast`) **or** `market`.
- **Phased, blocking calls** — typically **~7 min** (option `default`), **~3 min** (`perp_default`), **~30 s** (`market`); not async.
- **No RFQ / block trades.**
- **Positions:** `get_positions()` / `close()` help with inventory; the library still does not choose symbols or strategy sizes.
- **Coincall:** linear perps only (no dated futures); option fees may be absent from `ExecutionResult`.
- **Deribit inverse sizing:** public qty is BTC; the adapter sends USD notional.

---

## Project layout

```
CryoExecute/
├── README.md                 User documentation (this file)
├── CHANGELOG.md              Version history
├── AGENTS.md                 Notes for AI coding agents
├── execute.example.toml      Config template (Coincall production default)
├── execute.deribit-perp.example.toml  Deribit testnet perp template
├── accounts.example.toml     Named account registry template
├── .env.example              Credential template
├── pyproject.toml            Dependencies
├── cryoexecute/              Python package
└── tests/                    Unit + live tests (`pytest -m "not live"` for CI)
```

---

## Dependencies

- [requests](https://pypi.org/project/requests/) — HTTP / Deribit JSON-RPC
- [python-dotenv](https://pypi.org/project/python-dotenv/) — load `.env`
- [tomli](https://pypi.org/project/tomli/) — TOML on Python &lt; 3.11

---

## License

Proprietary. Confirm licensing before external distribution.

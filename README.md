# CryoExecute

Execute single Deribit or Coincall option trades with one command — no exchange API code, no manual repricing.

You pick the contract and quantity. CryoExecute places **limit orders** and walks them through **1–3 execution phases** (passive → fair → aggressive by default), repricing as the book moves, until the trade fills or all phases expire. A `buy()` or `sell()` call **blocks for minutes**, not milliseconds — that deliberate pacing is the core feature.

**Version 0.2.0** adds Coincall (USD-denominated) as the default exchange. Deribit remains fully supported.

> **Important:** CryoExecute is **not** a market-order wrapper. With the recommended `default` preset, your first phase posts at the **passive** side of the book (join the bid when buying) and waits up to two minutes before escalating. Do not expect an immediate fill at bid or ask unless you choose the `fast` preset (single aggressive phase, ~1 minute).

---

## Upgrading from 0.1.x

**Deribit users** with an existing `execute.toml` that sets `client_id` / `client_secret` (and no `exchange` field) are unchanged — config still infers `exchange = "deribit"`.

If you copy the new `execute.example.toml`, set `exchange = "deribit"` and use Deribit credentials, or keep your old file.

**New defaults** in `execute.example.toml`: Coincall production (`exchange = "coincall"`). Paste API keys into `.env` only.

See [CHANGELOG.md](CHANGELOG.md).

---

## Table of contents

1. [What this is (and is not)](#what-this-is-and-is-not)
2. [Core feature: phased execution and presets](#core-feature-phased-execution-and-presets)
3. [Prerequisites](#prerequisites)
4. [Installation](#installation)
5. [Your first trade](#your-first-trade)
6. [Coincall instrument names](#coincall-instrument-names)
7. [Deribit instrument names](#deribit-instrument-names)
8. [Buy, sell, and reduce-only](#buy-sell-and-reduce-only)
9. [Configuration](#configuration)
10. [How execution works](#how-execution-works)
11. [Execution phases](#execution-phases)
12. [Pricing modes](#pricing-modes)
13. [Requoting (repricing)](#requoting-repricing)
14. [Built-in presets](#built-in-presets)
15. [Python API](#python-api)
16. [Command-line interface](#command-line-interface)
17. [Results and status codes](#results-and-status-codes)
18. [Errors and exceptions](#errors-and-exceptions)
19. [Examples](#examples)
20. [Logs and troubleshooting](#logs-and-troubleshooting)
21. [Limitations](#limitations)

---

## What this is (and is not)

**CryoExecute is an execution layer.** It connects to Deribit or Coincall, places limit orders for one option at a time, manages fills through **timed execution phases**, and reports back.

| It does | It does not |
|---------|-------------|
| Buy or sell one option contract by symbol | Pick strikes or expiries for you |
| Walk through 1–3 **phased** limit orders (passive → fair → aggressive) | Fire instant market orders at bid/ask |
| Reprice unfilled orders as the book moves | Run a trading strategy or signals |
| Block until fill or phase timeout (~1–7 min depending on preset) | Handle multi-leg spreads atomically |
| Work on Deribit testnet/production and Coincall production | RFQ / block trades |

All runtime settings — API credentials, **preset or custom phases**, polling — live in a **single file**: `execute.toml`.

---

## Core feature: phased execution and presets

**Phased limit-order execution** is what CryoExecute does. Every `buy()` and `sell()` runs an ordered sequence of phases defined in `execute.toml`. Each phase posts a **limit** price (never a market order), waits for fills, reprices on a timer, then escalates to a more aggressive pricing mode if quantity remains.

### Built-in presets (recommended)

Set one line under `[execution]` — no need to hand-write phases unless you have special requirements:

```toml
[execution]
preset = "default"    # recommended for normal trading
```

| Preset | Phase sequence | Wall-clock (approx.) | When to use |
|--------|----------------|----------------------|-------------|
| **`default`** | passive 2m → fair 2m → aggressive 3m | **~7 min** | Normal trading; balance price vs fill certainty |
| **`patient`** | passive 3m → fair 2m → aggressive 2m | **~7 min** | Illiquid strikes; more time at passive |
| **`fast`** | aggressive 1m only | **~1 min** | Smoke tests, urgent exits, very liquid names |

Preset definitions live in `cryoexecute/presets.py`. When `preset` is set, any `[[phases]]` blocks in the file are **ignored**.

### What to expect on the first phase

With **`default`** or **`patient`**, phase 1 is **`passive`**:

- **Buy:** limit at the **bid** (you join buyers — you do **not** lift the ask).
- **Sell:** limit at the **ask** (you join sellers — you do **not** hit the bid).

The order may sit unfilled for the full phase duration (2–3 minutes). That is intentional. Only when the phase timer expires does CryoExecute advance to `fair`, then `aggressive` (crossing the spread with a small buffer). **`fast`** skips straight to aggressive — use it only when you accept paying the spread sooner.

### Blocking behaviour

`buy()` and `sell()` are **synchronous and blocking**. Your script or CLI process waits until:

1. The order fully fills, or
2. All configured phases exhaust their time budgets (returns `failed` or `partial`), or
3. An unrecoverable error occurs.

Plan timeouts, UI feedback, and test harnesses around these durations. Integration tests use `preset = "fast"` (~60 s); production workflows should normally use `default` or `patient`.

---

## Prerequisites

1. **Python 3.9 or newer**
2. **A Coincall or Deribit account** with API access and trade permissions
   - **Coincall** (default): production keys at [coincall.com](https://www.coincall.com)
   - **Deribit**: [testnet](https://test.deribit.com) for paper trading or [production](https://www.deribit.com) for live
3. **API credentials** in `.env` (see [Installation](#installation))
4. **The instrument symbol** for the option you want to trade
5. **Sufficient margin** on the account for the order

For Coincall, start with small size (`0.01` contracts minimum) until you are comfortable with symbols and **phase timing** (a `default` trade can take ~7 minutes).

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
preset = "default"    # passive → fair → aggressive (~7 min); see "Core feature" above
```

Use `preset = "fast"` only for quick smoke tests (~1 min, crosses spread immediately).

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
| `default` | ~7 minutes (passive first — may not fill for 2+ min) |
| `patient` | ~7 minutes (longer passive window) |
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

**Prices:** Coincall quotes premiums in **USD**. Use `result.avg_price` and `result.price_currency == "USD"`.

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

**Prices and fees:** Deribit quotes option premiums in **BTC**, not USD. All prices in `ExecutionResult` (`avg_price_btc`, `fee_btc`) use BTC. To approximate USD, multiply by the BTC index price at fill time.

---

## Buy, sell, and reduce-only

| Action | Method | Typical use |
|--------|--------|-------------|
| Buy | `ex.buy(symbol, qty)` | Open a long (buy a call or put) |
| Sell | `ex.sell(symbol, qty)` | Open a short (sell to open) |
| Sell reduce-only | `ex.sell(symbol, qty, reduce_only=True)` | Close an existing long |

**reduce-only** tells the exchange the order may only **reduce** an open position, not increase or flip it. Use this when closing a long you already hold.

Default for sells is controlled in config:

```toml
[execution]
sell_reduce_only = false   # set true if your app mostly closes longs
```

When `reduce_only=True`, CryoExecute uses the **close phases** from your config (`[[sell_phases]]` or shared `[[phases]]`).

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
preset = "default"                           # recommended; see "Core feature" section

[logging]
level = "INFO"
```

### Full example (Deribit testnet)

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
| `[execution]` | Polling, cleanup, sell default, **`preset`** (`default` \| `fast` \| `patient`) |
| `[logging]` | Log verbosity |
| `[[phases]]` | Shared phases for buy and sell (1–3 entries) |
| `[[buy_phases]]` | Optional buy-only phases (overrides `[[phases]]` for buys) |
| `[[sell_phases]]` | Optional sell-only phases (overrides `[[phases]]` for sells) |

**Rules:**

- Prefer **`execution.preset`** for standard behaviour (`default`, `fast`, `patient`). Custom `[[phases]]` only when you need non-standard timing.
- Use **`execution.preset`** *or* **`[[phases]]`**, not both (preset wins if both are set).
- Maximum **3 phases** per side.
- **`buy()` / `sell()` block** for the sum of phase durations (~7 min for `default`, ~1 min for `fast`).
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

An **execution phase** is a timed window with a **pricing strategy**. Phases run **in order** — CryoExecute does not skip ahead unless you configure a single-phase preset like `fast`.

**The `default` preset (recommended):**

| Phase | Duration | Buy behaviour | Fill expectation |
|-------|----------|---------------|------------------|
| 1 — Passive | 2 min | Limit at **bid** (join buyers) | Often **no fill** — waits for a seller to hit you |
| 2 — Fair | 2 min | Slide from fair toward ask | More likely to fill; modestly worse price |
| 3 — Aggressive | 3 min | Ask × (1 + 2% buffer) | Prioritises fill; crosses the spread |

Total wall-clock ≈ **sum of phase durations** plus a short grace period (~15 s) for exchange reporting lag.

**Why phases matter:** A market order fills instantly at a poor price. A passive limit alone might never fill. Phases deliberately trade off **price quality** and **certainty of execution** over several minutes. This is the product — not a bug or network delay.

Configure custom phases in TOML (1–3 entries) when presets are not enough:

```toml
[[phases]]
pricing = "passive"
duration_sec = 120
reprice_interval_sec = 60

[[phases]]
pricing = "aggressive"
duration_sec = 60
buffer_pct = 2.0
```

Or pick a [built-in preset](#built-in-presets) — **preferred for most users**.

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

Presets are **standardized phase sequences** — the primary way to configure execution. They are defined in `cryoexecute/presets.py` and referenced from `execute.toml`:

```toml
[execution]
preset = "default"
```

| Preset | Phases | Total time (approx.) | Best for |
|--------|--------|----------------------|----------|
| **`default`** | passive 2m → fair 2m → aggressive 3m | **~7 min** | Normal trading; starts passive, escalates only if needed |
| **`patient`** | passive 3m → fair (0.5 aggression) 2m → aggressive 2m | **~7 min** | Illiquid options; extended passive window |
| **`fast`** | aggressive 1m only | **~1 min** | Integration tests, urgent fills, liquid contracts — **not** the default trading pattern |

**Choosing a preset:**

- **Opening or closing a position in production** → `default` or `patient`
- **Live test / CI / “does auth work?”** → `fast` (see `tests/live/`)
- **Caller expects immediate fill** → wrong tool unless you use `fast`; even then expect ~60 s of repricing, not a market sweep

When `preset` is set, any `[[phases]]` in the file are **ignored**. To use custom phases, remove or comment out `preset`.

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
result = ex.buy(
    symbol="BTC-28MAR26-100000-C",
    qty=0.5,
    reduce_only=False,       # optional; True only when closing a short
)

result = ex.sell(
    symbol="BTC-28MAR26-100000-C",
    qty=0.5,
    reduce_only=True,        # optional; closes long only
)
```

### Inspect results

```python
result.success          # True only when status == "filled"
result.status           # "filled" | "failed" | "partial" | "refused"
result.symbol
result.side             # "buy" | "sell"
result.requested_qty
result.filled_qty
result.avg_price_btc    # Deribit fills only (BTC); None on Coincall
result.fee_btc          # Deribit fees in BTC (None if unavailable)
result.avg_price        # fill price in native currency (since 0.2.0)
result.price_currency   # "USD" (Coincall) or "BTC" (Deribit)
result.fee              # fee in native currency (often None on Coincall)
result.order_id         # exchange order ID of the final leg
result.phases_total     # number of phases configured for this direction
result.elapsed_sec      # wall-clock seconds
result.error            # human-readable message when not filled (None on success)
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
| `buy()` / `sell()` | `ValueError` | `qty <= 0` |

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

### Open a long — buy a put

```python
from cryoexecute import DeribitExecutor

ex = DeribitExecutor.from_config_file("execute.toml")
result = ex.buy("BTC-28MAR26-90000-P", qty=0.2)

print(f"{result.status}: filled {result.filled_qty}/{result.requested_qty}")
if result.avg_price_btc:
    print(f"Premium: {result.avg_price_btc:.6f} BTC")
```

### Close a long — sell reduce-only

You hold 0.2 contracts of `BTC-28MAR26-90000-P` and want to exit:

```python
result = ex.sell("BTC-28MAR26-90000-P", qty=0.2, reduce_only=True)
```

Or set the default in config:

```toml
[execution]
sell_reduce_only = true
```

```python
result = ex.sell("BTC-28MAR26-90000-P", qty=0.2)
```

### Quick test with `fast` preset

```toml
[account]
environment   = "testnet"
client_id     = "${DERIBIT_CLIENT_ID_TEST}"
client_secret = "${DERIBIT_CLIENT_SECRET_TEST}"

[execution]
preset = "fast"

[logging]
level = "INFO"
```

```bash
cryoexecute -c execute.toml buy BTC-28MAR26-95000-P 0.1
```

### Different behaviour for buy vs sell

Patient on entry, aggressive on exit:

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
| Order open for minutes, no fill yet | **Expected** with `default`/`patient` phase 1 (passive). Wait for phase escalation or use `fast` |
| `refused` immediately | Symbol typo? Market open? Any bid/ask on the book? |
| `failed` after long wait | Phases too passive for this contract; try `fast` or shorter `duration_sec` on early phases |
| `partial` fill | Normal in thin markets; reduce size or use more aggressive final phase |
| `Invalid params` from exchange | Coincall: qty below 0.01; Deribit: qty below 0.1 or not a 0.1 increment |
| Auth errors | Wrong environment (testnet key on production or vice versa) |

### Testnet vs production

| | Coincall testnet | Coincall production | Deribit testnet | Deribit production |
|---|------------------|---------------------|-----------------|-------------------|
| Config | `exchange = "coincall"`, `environment = "testnet"` | `environment = "production"` (default) | `exchange = "deribit"`, `environment = "testnet"` | `environment = "production"` |
| API host | betaapi.coincall.com | api.coincall.com | test.deribit.com | www.deribit.com |

Always verify `environment` and `exchange` match the API keys in `.env`.

---

## Limitations

- **Single leg only** — one symbol per `buy()` / `sell()` call.
- **Limit orders only** — no market-order mode; aggression comes from phase pricing (`aggressive` crosses spread after passive/fair phases).
- **Phased, blocking calls** — `buy()` / `sell()` wait through all phases (typically **~7 min** with `default`, **~1 min** with `fast`); not async, not instant.
- **No RFQ / block trades** — limit-order execution only.
- **No position discovery** — you must track what you hold; the library does not choose symbols or sizes.
- **Coincall fees** — not reported in `ExecutionResult` today.

---

## Project layout

```
CryoExecute/
├── README.md                 User documentation (this file)
├── CHANGELOG.md              Version history
├── AGENTS.md                 Notes for AI coding agents
├── execute.example.toml      Config template (Coincall production default)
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

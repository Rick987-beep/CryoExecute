# CryoExecute

Execute single Deribit option trades with one command — no exchange API code, no manual repricing, no tick-size math.

You pick the contract and quantity. CryoExecute places limit orders, watches the book, reprices when the market moves, and returns a structured result when the trade finishes (or fails).

---

## Table of contents

1. [What this is (and is not)](#what-this-is-and-is-not)
2. [Prerequisites](#prerequisites)
3. [Installation](#installation)
4. [Your first trade](#your-first-trade)
5. [Deribit instrument names](#deribit-instrument-names)
6. [Buy, sell, and reduce-only](#buy-sell-and-reduce-only)
7. [Configuration](#configuration)
8. [How execution works](#how-execution-works)
9. [Execution phases](#execution-phases)
10. [Pricing modes](#pricing-modes)
11. [Requoting (repricing)](#requoting-repricing)
12. [Built-in presets](#built-in-presets)
13. [Python API](#python-api)
14. [Command-line interface](#command-line-interface)
15. [Results and status codes](#results-and-status-codes)
16. [Errors and exceptions](#errors-and-exceptions)
17. [Examples](#examples)
18. [Logs and troubleshooting](#logs-and-troubleshooting)
19. [Limitations](#limitations)

---

## What this is (and is not)

**CryoExecute is an execution layer.** It connects to Deribit, places limit orders for one option at a time, manages fills, and reports back.

| It does | It does not |
|---------|-------------|
| Buy or sell one option contract by symbol | Pick strikes or expiries for you |
| Reprice unfilled orders as the book moves | Run a trading strategy or signals |
| Walk through 1–3 configurable execution phases | Handle multi-leg spreads atomically |
| Work on Deribit testnet and production | Support other exchanges |

All runtime settings — API credentials, execution timing, phase behaviour — live in a **single file**: `execute.toml`.

---

## Prerequisites

1. **Python 3.9 or newer**
2. **A Deribit account** with API access enabled  
   - [Deribit testnet](https://test.deribit.com) for paper trading  
   - [Deribit production](https://www.deribit.com) for live trading
3. **API credentials** — create a key with trade permissions (read + trade; withdraw not required)
4. **The instrument name** of the option you want to trade (see below)
5. **Sufficient margin** on the account for the order

Start on **testnet** until you are comfortable with symbols, quantities, and phase timing.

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

Edit `.env` with your Deribit API credentials (see [Configuration](#configuration)).

Verify the install:

```bash
python -m pytest tests/ -v
cryoexecute --help
```

---

## Your first trade

### 1. Configure credentials

In `.env` (testnet example):

```env
DERIBIT_CLIENT_ID_TEST=your_client_id
DERIBIT_CLIENT_SECRET_TEST=your_client_secret
```

In `execute.toml`:

```toml
[account]
environment   = "testnet"
client_id     = "${DERIBIT_CLIENT_ID_TEST}"
client_secret = "${DERIBIT_CLIENT_SECRET_TEST}"

[execution]
preset = "fast"    # single aggressive phase — good for first tests

[logging]
level = "INFO"
```

Using `preset = "fast"` avoids configuring phases manually. For production-style execution, switch to `preset = "default"` later.

### 2. Find an instrument name

On Deribit, each option has a unique string like `BTC-28MAR26-95000-P`. See [Deribit instrument names](#deribit-instrument-names).

You can copy the name from the Deribit web UI (instrument detail) or from the API.

### 3. Execute

**Python:**

```python
from cryoexecute import DeribitExecutor

ex = DeribitExecutor.from_config_file("execute.toml")
result = ex.buy("BTC-28MAR26-95000-P", qty=0.1)

if result.success:
    print(f"Filled {result.filled_qty} @ {result.avg_price_btc} BTC")
else:
    print(f"Failed: {result.status} — {result.error}")
```

**CLI:**

```bash
cryoexecute --config execute.toml buy BTC-28MAR26-95000-P 0.1
```

The call **blocks** until the order fills, all phases expire, or an unrecoverable error occurs. Typical duration depends on your phases (e.g. `fast` ≈ 60 seconds, `default` ≈ 7 minutes).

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

**reduce-only** tells Deribit the order may only **reduce** an open position, not increase or flip it. Use this when closing a long you already hold.

Default for sells is controlled in config:

```toml
[execution]
sell_reduce_only = false   # set true if your app mostly closes longs
```

When `reduce_only=True`, CryoExecute uses the **close phases** from your config (`[[sell_phases]]` or shared `[[phases]]`).

---

## Configuration

Everything goes in **`execute.toml`**. Secrets use `${ENV_VAR}` placeholders expanded from `.env` in the same directory.

### Full example

```toml
[account]
environment   = "testnet"                        # "testnet" | "production"
client_id     = "${DERIBIT_CLIENT_ID_TEST}"
client_secret = "${DERIBIT_CLIENT_SECRET_TEST}"
# base_url = "https://test.deribit.com"          # optional override

[execution]
poll_interval_sec  = 2.0                         # how often to check for fills (seconds)
cancel_on_timeout  = true                        # cancel resting orders when done
sell_reduce_only   = false                       # default for sell()
# preset = "default"                             # OR use [[phases]] below

[logging]
level = "INFO"                                   # DEBUG | INFO | WARNING | ERROR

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
| `[account]` | Deribit environment and API credentials |
| `[execution]` | Polling, cleanup, sell default, optional `preset` |
| `[logging]` | Log verbosity |
| `[[phases]]` | Shared phases for buy and sell (1–3 entries) |
| `[[buy_phases]]` | Optional buy-only phases (overrides `[[phases]]` for buys) |
| `[[sell_phases]]` | Optional sell-only phases (overrides `[[phases]]` for sells) |

**Rules:**

- Use **`execution.preset`** *or* **`[[phases]]`**, not both (preset wins if both are set).
- Maximum **3 phases** per side.
- Production credentials: set `environment = "production"` and use `${DERIBIT_CLIENT_ID_PROD}` / `${DERIBIT_CLIENT_SECRET_PROD}` in `.env`.

**Security:** Add `execute.toml` and `.env` to `.gitignore`. Never commit live API secrets.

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

An **execution phase** is a time window with a **pricing strategy**. Phases run **in order**. The idea: try to get a good price first; escalate aggression if the market does not fill you.

**Example — three phases (the `default` preset):**

| Phase | Duration | Behaviour |
|-------|----------|-----------|
| 1 — Passive | 2 min | Post at the best passive price (join the bid when buying, join the ask when selling). Wait for someone to trade with you. |
| 2 — Fair | 2 min | Move toward fair value / mid. More likely to fill, slightly worse price. |
| 3 — Aggressive | 3 min | Cross the spread with a small buffer. Prioritise fill over price. |

Total wall-clock time ≈ **sum of phase durations** plus a short grace period (~15 s) for exchange reporting lag.

**Why phases matter:** A single market order would fill instantly but often at a bad price. A single passive limit might never fill. Phases balance **price quality** and ** certainty of execution**.

Configure phases in TOML:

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

Or pick a preset (see [Built-in presets](#built-in-presets)).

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

Requoting is safe: the order manager polls Deribit before and after each cancel to capture any fills that landed during the transition, so quantity is not double-filled.

You do not call requote yourself. Tune behaviour with `reprice_interval_sec` (how sticky your price is) and phase `duration_sec` (how long before escalation).

**Example:** Phase 1 is passive with `duration_sec = 120` and `reprice_interval_sec = 60`. The order rests at the bid. Every 60 seconds, if still unfilled, the price updates to the current bid. After 120 seconds total, phase 2 starts with a new pricing mode.

---

## Built-in presets

Presets are ready-made phase sequences. Set in config:

```toml
[execution]
preset = "default"
```

| Preset | Phases | Total time (approx.) | Best for |
|--------|--------|------------------------|----------|
| `default` | passive 2m → fair 2m → aggressive 3m | ~7 min | General use; balance price and fill rate |
| `fast` | aggressive 1m | ~1 min | Tests, urgent fills, liquid contracts |
| `patient` | passive 3m → fair 2m → aggressive 2m | ~7 min | Illiquid options; more time at passive |

When `preset` is set, any `[[phases]]` in the file are **ignored**.

---

## Python API

### Load config and create executor

```python
from cryoexecute import DeribitExecutor, load_config

# Option A: one step
ex = DeribitExecutor.from_config_file("execute.toml")

# Option B: load config separately (e.g. inspect before trading)
cfg = load_config("execute.toml")
ex = DeribitExecutor.from_config(cfg)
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
result.avg_price_btc    # average fill price in BTC (None if no fill)
result.fee_btc          # total fees in BTC (None if unavailable)
result.order_id         # Deribit order ID of the final leg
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
  "symbol": "BTC-28MAR26-100000-C",
  "side": "buy",
  "requested_qty": 0.5,
  "filled_qty": 0.5,
  "avg_price_btc": 0.0123,
  "fee_btc": 0.00015,
  "order_id": "123456789",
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

- `avg_price_btc` — volume-weighted average across fills for this execution.
- `fee_btc` — trading fees reported by Deribit (always positive magnitude).
- `order_id` — ID of the active/final order on Deribit; useful for support tickets.
- `phases_total` — how many phases were configured for this direction (buy vs close sell).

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
| `refused` immediately | Symbol typo? Market open? Any bid/ask on the book? |
| `failed` after long wait | Phases too passive; try `fast` or lower `duration_sec` on early phases |
| `partial` fill | Normal in thin markets; reduce size or use more aggressive final phase |
| `Invalid params` from Deribit | Qty below 0.1 or not a 0.1 increment |
| Auth errors | Wrong environment (testnet key on production or vice versa) |

### Testnet vs production

| | Testnet | Production |
|---|---------|------------|
| Config | `environment = "testnet"` | `environment = "production"` |
| URL | test.deribit.com | www.deribit.com |
| Funds | Test BTC (free) | Real money |

Always verify `environment` matches the API keys in `.env`.

---

## Limitations

- **Single leg only** — one symbol per `buy()` / `sell()` call.
- **Deribit only** — no Coincall, Binance, etc.
- **Limit orders** — no pure market-order mode; use an `aggressive` phase instead.
- **Blocking calls** — `buy()` / `sell()` wait until done; not async.
- **BTC-denominated premiums** — you convert to USD yourself if needed.
- **No position discovery** — you must track what you hold; the library does not choose symbols or sizes.

---

## Project layout

```
CryoExecute/
├── README.md                 User documentation (this file)
├── AGENTS.md                 Notes for AI coding agents
├── execute.example.toml      Config template
├── .env.example              Credential template
├── pyproject.toml            Dependencies
├── cryoexecute/              Python package
└── tests/                    Unit tests
```

---

## Dependencies

- [requests](https://pypi.org/project/requests/) — HTTP / Deribit JSON-RPC
- [python-dotenv](https://pypi.org/project/python-dotenv/) — load `.env`
- [tomli](https://pypi.org/project/tomli/) — TOML on Python &lt; 3.11

---

## License

Proprietary. Confirm licensing before external distribution.

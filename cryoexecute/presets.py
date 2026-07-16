"""
Built-in execution presets (1–3 phases).

Presets are the **recommended** way to configure execution.  Reference from
``execute.toml``::

    [execution]
    preset = "default"        # options
    # preset = "perp_default" # perpetuals / dated futures

Option schedules stay slow and maker-friendly. Perp/futures schedules are
shorter with tighter aggressive buffers and faster requotes.

| Preset         | Product              | Phases                                      | ~Wall-clock |
|----------------|----------------------|---------------------------------------------|-------------|
| default        | options              | passive 2m → fair 2m → aggressive 3m        | 7 min       |
| patient        | options (illiquid)   | passive 3m → fair 2m → aggressive 2m        | 7 min       |
| fast           | options              | aggressive 1m only                          | 1 min       |
| perp_default   | perps / futures      | passive 1m → fair 1m → aggressive 1m        | 3 min       |
| perp_fast      | perps / futures      | aggressive 1m (0.5% buffer)                 | 1 min       |
| market         | perps / futures only | single market order                         | ~30 s       |

Custom ``[[phases]]`` in TOML override presets only when ``preset`` is unset.
"""

from cryoexecute.execution.profiles import PhaseConfig

# ── Options (unchanged product contract) ───────────────────────────────────

# passive → fair → aggressive (7 min total) — recommended for options
DEFAULT_PHASES = [
    PhaseConfig(pricing="passive", duration_seconds=120.0, reprice_interval=60.0),
    PhaseConfig(
        pricing="fair",
        fair_aggression=0.0,
        duration_seconds=120.0,
        reprice_interval=30.0,
    ),
    PhaseConfig(
        pricing="aggressive",
        buffer_pct=2.0,
        duration_seconds=180.0,
        reprice_interval=30.0,
    ),
]

# Single aggressive phase — option smoke tests / urgent option fills
FAST_PHASES = [
    PhaseConfig(
        pricing="aggressive",
        buffer_pct=2.0,
        duration_seconds=60.0,
        reprice_interval=15.0,
    ),
]

# Patient: longer passive window for illiquid options
PATIENT_PHASES = [
    PhaseConfig(pricing="passive", duration_seconds=180.0, reprice_interval=60.0),
    PhaseConfig(
        pricing="fair",
        fair_aggression=0.5,
        duration_seconds=120.0,
        reprice_interval=30.0,
    ),
    PhaseConfig(
        pricing="aggressive",
        buffer_pct=2.0,
        duration_seconds=120.0,
        reprice_interval=30.0,
    ),
]

# ── Perpetuals / dated futures (faster books) ──────────────────────────────

# passive → fair → aggressive (3 min) — liquid futures/perps
PERP_DEFAULT_PHASES = [
    PhaseConfig(pricing="passive", duration_seconds=60.0, reprice_interval=10.0),
    PhaseConfig(
        pricing="fair",
        fair_aggression=0.0,
        duration_seconds=60.0,
        reprice_interval=10.0,
    ),
    PhaseConfig(
        pricing="aggressive",
        buffer_pct=0.5,
        duration_seconds=60.0,
        reprice_interval=10.0,
    ),
]

PERP_FAST_PHASES = [
    PhaseConfig(
        pricing="aggressive",
        buffer_pct=0.5,
        duration_seconds=60.0,
        reprice_interval=10.0,
    ),
]

# Immediate market order — futures/perps only (facade enforces)
MARKET_PHASES = [
    PhaseConfig(mode="market", duration_seconds=30.0, reprice_interval=5.0),
]

# Presets that may only be used on perpetuals / dated futures (not options)
DERIVATIVE_ONLY_PRESETS = frozenset({"perp_default", "perp_fast", "market"})

PRESETS = {
    "default": DEFAULT_PHASES,
    "fast": FAST_PHASES,
    "patient": PATIENT_PHASES,
    "perp_default": PERP_DEFAULT_PHASES,
    "perp_fast": PERP_FAST_PHASES,
    "market": MARKET_PHASES,
}

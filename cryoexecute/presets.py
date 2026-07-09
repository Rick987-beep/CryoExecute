"""
Built-in execution presets (1–3 limit-order phases).

Presets are the **recommended** way to configure execution.  Reference from
``execute.toml``::

    [execution]
    preset = "default"

Each preset is an ordered escalation from passive pricing toward aggressive
limit prices.  ``buy()`` / ``sell()`` block for roughly the sum of phase
durations below — they do **not** behave like market orders.

| Preset    | Phases                                      | ~Wall-clock |
|-----------|---------------------------------------------|-------------|
| default   | passive 2m → fair 2m → aggressive 3m        | 7 min       |
| patient   | passive 3m → fair 2m → aggressive 2m        | 7 min       |
| fast      | aggressive 1m only                          | 1 min       |

Custom ``[[phases]]`` in TOML override presets only when ``preset`` is unset.
"""

from cryoexecute.execution.profiles import PhaseConfig

# passive → fair → aggressive (7 min total) — recommended for production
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

# Single aggressive phase — integration tests and urgent fills only
FAST_PHASES = [
    PhaseConfig(
        pricing="aggressive",
        buffer_pct=2.0,
        duration_seconds=60.0,
        reprice_interval=15.0,
    ),
]

# Patient: longer passive window, then fair, then aggressive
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

PRESETS = {
    "default": DEFAULT_PHASES,
    "fast": FAST_PHASES,
    "patient": PATIENT_PHASES,
}

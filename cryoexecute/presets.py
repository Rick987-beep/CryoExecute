"""
Built-in execution presets (1–3 limit-order phases).

Presets are referenced from execute.toml via ``execution.preset = "default"``.
"""

from cryoexecute.execution.profiles import PhaseConfig

# passive → fair → aggressive (7 min total)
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

# Single aggressive phase for quick fills
FAST_PHASES = [
    PhaseConfig(
        pricing="aggressive",
        buffer_pct=2.0,
        duration_seconds=60.0,
        reprice_interval=15.0,
    ),
]

# Patient: two passive phases then aggressive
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

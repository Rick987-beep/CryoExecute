"""
Execution phase profiles for limit-order fill management.

Each profile is an ordered list of up to three phases.  FillManager walks
through phases in order, repricing unfilled orders until filled or exhausted.

Phases are the core execution model: callers should expect multi-minute
blocking and passive-first pricing unless configured otherwise (see presets).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class PhaseConfig:
    """One phase in a multi-phase execution plan (limit orders only)."""

    mode: str = "limit"  # only "limit" supported in cryoexecute v1
    pricing: str = "aggressive"
    duration_seconds: float = 30.0
    buffer_pct: float = 2.0
    fair_aggression: float = 0.0
    reprice_interval: float = 30.0
    min_price_pct_of_fair: Optional[float] = None
    min_floor_price: Optional[float] = None
    no_bid_fallback_spread_pct: Optional[float] = None

    _ALLOWED_PRICING = {
        "aggressive", "mid", "top_of_book", "mark", "passive", "fair",
    }

    def __post_init__(self):
        if self.mode != "limit":
            raise ValueError("cryoexecute v1 supports limit phases only (mode='limit')")
        if self.pricing not in self._ALLOWED_PRICING:
            raise ValueError(
                f"Unknown pricing '{self.pricing}', "
                f"must be one of {sorted(self._ALLOWED_PRICING)}"
            )
        if self.duration_seconds < 10:
            self.duration_seconds = 10.0
        if self.reprice_interval < 10:
            self.reprice_interval = 10.0


@dataclass
class ExecutionProfile:
    """Named execution profile with separate open and close phase lists."""

    name: str
    open_phases: List[PhaseConfig] = field(default_factory=list)
    close_phases: List[PhaseConfig] = field(default_factory=list)
    open_atomic: bool = True
    close_best_effort: bool = True

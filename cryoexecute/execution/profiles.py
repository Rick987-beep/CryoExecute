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
    """One phase in a multi-phase execution plan.

    ``mode="limit"`` (default) uses orderbook pricing and phased repricing.
    ``mode="market"`` places a single market order and polls until filled
    or ``duration_seconds`` elapses (futures/perps only at the facade).
    """

    mode: str = "limit"  # "limit" | "market"
    pricing: str = "aggressive"
    duration_seconds: float = 30.0
    buffer_pct: float = 2.0
    fair_aggression: float = 0.0
    reprice_interval: float = 30.0
    min_price_pct_of_fair: Optional[float] = None
    min_floor_price: Optional[float] = None
    no_bid_fallback_spread_pct: Optional[float] = None

    _ALLOWED_MODES = {"limit", "market"}
    _ALLOWED_PRICING = {
        "aggressive", "mid", "top_of_book", "mark", "passive", "fair",
    }

    def __post_init__(self):
        if self.mode not in self._ALLOWED_MODES:
            raise ValueError(
                f"Unknown mode '{self.mode}', must be one of {sorted(self._ALLOWED_MODES)}"
            )
        if self.mode == "limit" and self.pricing not in self._ALLOWED_PRICING:
            raise ValueError(
                f"Unknown pricing '{self.pricing}', "
                f"must be one of {sorted(self._ALLOWED_PRICING)}"
            )
        min_duration = 5.0 if self.mode == "market" else 10.0
        min_reprice = 5.0 if self.mode == "market" else 10.0
        if self.duration_seconds < min_duration:
            self.duration_seconds = min_duration
        if self.reprice_interval < min_reprice:
            self.reprice_interval = min_reprice


@dataclass
class ExecutionProfile:
    """Named execution profile with separate open and close phase lists."""

    name: str
    open_phases: List[PhaseConfig] = field(default_factory=list)
    close_phases: List[PhaseConfig] = field(default_factory=list)
    open_atomic: bool = True
    close_best_effort: bool = True

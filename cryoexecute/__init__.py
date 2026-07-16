"""
CryoExecute — Single-leg Deribit and Coincall execution for options,
perpetuals, and (Deribit) dated futures.

**Options** use phased limit presets ``default`` / ``fast`` / ``patient``.
**Perps/futures** use ``perp_default`` / ``perp_fast`` / ``market``.

Quick start (Coincall option)::

    from cryoexecute import executor_from_config, load_config

    cfg = load_config("execute.toml")   # preset = "default" → ~7 min
    ex = executor_from_config(cfg)
    result = ex.buy("BTCUSD-10JUL26-63000-C", qty=0.01)

Deribit perpetual::

    from cryoexecute import DeribitExecutor

    ex = DeribitExecutor.from_config_file("execute.toml")  # preset = market|perp_default
    r1 = ex.buy("BTC-PERPETUAL", 0.1)
    r2 = ex.close("BTC-PERPETUAL")
"""

from cryoexecute.config import ExecuteConfig, load_config
from cryoexecute.executor import CoincallExecutor, DeribitExecutor, executor_from_config
from cryoexecute.result import ExecutionResult

__version__ = "0.3.0"

__all__ = [
    "CoincallExecutor",
    "DeribitExecutor",
    "ExecuteConfig",
    "ExecutionResult",
    "executor_from_config",
    "load_config",
    "__version__",
]

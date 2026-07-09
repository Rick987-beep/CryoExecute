"""
CryoExecute — Single-leg Deribit and Coincall option execution.

**Phased limit-order execution** is the core behaviour: ``buy()`` and ``sell()``
block while FillManager walks 1–3 phases (passive → fair → aggressive with the
``default`` preset in ``execute.toml``).  Orders are **not** market sweeps —
phase 1 typically rests at the passive side of the book for minutes before
escalating.

Presets (``default``, ``fast``, ``patient``) are defined in ``cryoexecute.presets``.
Set ``execution.preset`` in config; see README "Core feature" section.

Quick start (Coincall — default in execute.example.toml)::

    from cryoexecute import executor_from_config, load_config

    cfg = load_config("execute.toml")   # preset = "default" → ~7 min blocking
    ex = executor_from_config(cfg)
    result = ex.buy("BTCUSD-10JUL26-63000-C", qty=0.01)
    print(result.status, result.avg_price, result.price_currency)

Deribit (set ``exchange = "deribit"`` in execute.toml)::

    from cryoexecute import DeribitExecutor

    ex = DeribitExecutor.from_config_file("execute.toml")
    result = ex.buy("BTC-28MAR26-100000-C", qty=0.5)
    print(result.status, result.filled_qty, result.avg_price_btc)
"""

from cryoexecute.config import ExecuteConfig, load_config
from cryoexecute.executor import CoincallExecutor, DeribitExecutor, executor_from_config
from cryoexecute.result import ExecutionResult

__version__ = "0.2.0"

__all__ = [
    "CoincallExecutor",
    "DeribitExecutor",
    "ExecuteConfig",
    "ExecutionResult",
    "executor_from_config",
    "load_config",
    "__version__",
]

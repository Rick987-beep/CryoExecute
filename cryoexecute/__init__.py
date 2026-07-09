"""
CryoExecute — Single-leg Deribit and Coincall option execution.

Blocking buy/sell API with phased limit-order repricing.  All settings live
in one ``execute.toml`` file (account, phases, polling).

Quick start (Coincall — default in execute.example.toml)::

    from cryoexecute import executor_from_config, load_config

    cfg = load_config("execute.toml")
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

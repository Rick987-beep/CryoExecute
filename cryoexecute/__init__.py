"""
CryoExecute — Single-leg Deribit option execution.

Blocking buy/sell API with phased limit-order repricing.  All settings live
in one ``execute.toml`` file (account, phases, polling).

Quick start::

    from cryoexecute import DeribitExecutor

    ex = DeribitExecutor.from_config_file("execute.toml")
    result = ex.buy("BTC-28MAR26-100000-C", qty=0.5)
    print(result.status, result.filled_qty, result.avg_price_btc)
"""

from cryoexecute.config import ExecuteConfig, load_config
from cryoexecute.executor import DeribitExecutor
from cryoexecute.result import ExecutionResult

__version__ = "0.1.0"

__all__ = [
    "DeribitExecutor",
    "ExecuteConfig",
    "ExecutionResult",
    "load_config",
    "__version__",
]

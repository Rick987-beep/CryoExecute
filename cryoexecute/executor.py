"""
Blocking single-leg option executors (Deribit and Coincall).

Wire-up::

    execute.toml  →  load_config()  →  DeribitExecutor | CoincallExecutor  →  buy() / sell()

Each ``buy()`` / ``sell()`` runs the phased FillManager loop: 1–3 limit-order
phases from config (see ``execution.preset`` or ``[[phases]]``).  Calls block
for the sum of phase durations — typically ~7 minutes with the ``default``
preset, not milliseconds.  Phase 1 is usually passive (join bid/ask, no spread
cross) unless ``preset = "fast"``.

Shared execution logic lives in module-level helpers so both exchange-specific
executor classes stay thin.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Optional, Union

from cryoexecute.config import ExecuteConfig, load_config
from cryoexecute.execution.currency import Currency
from cryoexecute.execution.fill_manager import FillManager
from cryoexecute.execution.fill_result import FillResult, FillStatus
from cryoexecute.exchanges.coincall import build_coincall
from cryoexecute.exchanges.deribit import build_deribit
from cryoexecute.order_manager import OrderManager, OrderPurpose
from cryoexecute.result import ExecutionResult

logger = logging.getLogger(__name__)

# Extra seconds beyond phase sum for grace tick + exchange lag
_TIMEOUT_BUFFER_SEC = 15.0


def executor_from_config(config: ExecuteConfig) -> Union["DeribitExecutor", "CoincallExecutor"]:
    """Return ``CoincallExecutor`` or ``DeribitExecutor`` based on ``config.account.exchange``."""
    if config.account.exchange == "coincall":
        return CoincallExecutor(config)
    return DeribitExecutor(config)


def _setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _poll_until_done(
    mgr: FillManager,
    result: FillResult,
    deadline: float,
    poll_interval_sec: float,
) -> FillResult:
    terminal = {FillStatus.FILLED, FillStatus.FAILED, FillStatus.REFUSED}
    while result.status not in terminal:
        if time.time() >= deadline:
            logger.warning("Execution deadline reached — stopping poll loop")
            break
        time.sleep(poll_interval_sec)
        result = mgr.check()
    return result


def _failed_result(
    symbol: str,
    side: str,
    qty: float,
    phases_total: int,
    started: float,
    error: str,
    price_currency: str = "BTC",
) -> ExecutionResult:
    return ExecutionResult(
        status="failed",
        symbol=symbol,
        side=side,
        requested_qty=qty,
        filled_qty=0.0,
        avg_price_btc=None,
        fee_btc=None,
        order_id=None,
        phases_total=phases_total,
        elapsed_sec=time.time() - started,
        error=error,
        avg_price=None,
        price_currency=price_currency,
        fee=None,
        fee_currency=None,
    )


def _to_execution_result(
    result: FillResult,
    symbol: str,
    side: str,
    requested_qty: float,
    started: float,
    default_currency: str = "BTC",
) -> ExecutionResult:
    leg = result.legs[0] if result.legs else None
    filled_qty = leg.filled_qty if leg else 0.0
    order_id = leg.order_id if leg else None

    price_currency = default_currency
    avg_price = None
    fee = None
    fee_currency = None
    avg_price_btc = None
    fee_btc = None

    if leg and leg.fill_price is not None:
        avg_price = float(leg.fill_price.amount)
        price_currency = leg.fill_price.currency.value
        if leg.fill_price.currency == Currency.BTC:
            avg_price_btc = avg_price
    if leg and leg.fee is not None:
        fee = float(leg.fee.amount)
        fee_currency = leg.fee.currency.value
        if leg.fee.currency == Currency.BTC:
            fee_btc = fee

    if result.status == FillStatus.FILLED:
        status = "filled"
    elif result.status == FillStatus.REFUSED:
        status = "refused"
    elif filled_qty > 0:
        status = "partial"
    else:
        status = "failed"

    return ExecutionResult(
        status=status,
        symbol=symbol,
        side=side,
        requested_qty=requested_qty,
        filled_qty=filled_qty,
        avg_price_btc=avg_price_btc,
        fee_btc=fee_btc,
        order_id=order_id,
        phases_total=result.phase_total,
        elapsed_sec=result.elapsed_seconds or (time.time() - started),
        error=result.error,
        avg_price=avg_price,
        price_currency=price_currency,
        fee=fee,
        fee_currency=fee_currency,
    )


def _run_execution(
    config: ExecuteConfig,
    order_manager: OrderManager,
    market_data,
    symbol: str,
    qty: float,
    side: str,
    reduce_only: bool,
    is_close: bool,
    result_currency: str,
) -> ExecutionResult:
    if qty <= 0:
        raise ValueError("qty must be > 0")

    profile = config.build_profile()
    lifecycle_id = f"exec-{uuid.uuid4().hex[:12]}"
    direction = "close" if is_close else "open"
    purpose = OrderPurpose.CLOSE_LEG if is_close else OrderPurpose.OPEN_LEG

    mgr = FillManager(
        order_manager=order_manager,
        market_data=market_data,
        profile=profile,
        direction=direction,
    )

    legs = [{"symbol": symbol, "qty": qty, "side": side}]
    started = time.time()
    deadline = started + config.total_timeout_sec + _TIMEOUT_BUFFER_SEC
    phases_total = len(profile.close_phases if is_close else profile.open_phases)

    logger.info(
        "Starting %s %s x %s (reduce_only=%s, lifecycle=%s)",
        side, qty, symbol, reduce_only, lifecycle_id,
    )

    result = None
    try:
        result = mgr.place_all(
            legs=legs,
            lifecycle_id=lifecycle_id,
            purpose=purpose,
            reduce_only=reduce_only,
        )
        result = _poll_until_done(
            mgr, result, deadline, config.execution.poll_interval_sec
        )
    except Exception as exc:
        logger.exception("Execution failed for %s", symbol)
        return _failed_result(
            symbol, side, qty, phases_total, started, str(exc), result_currency
        )
    finally:
        if (
            result is not None
            and result.status != FillStatus.FILLED
            and config.execution.cancel_on_timeout
        ):
            try:
                mgr.cancel_all()
            except Exception:
                logger.warning("cancel_all failed for %s", lifecycle_id)

    return _to_execution_result(
        result, symbol, side, qty, started, default_currency=result_currency
    )


class DeribitExecutor:
    """
    Single-leg Deribit option buyer/seller with phased limit execution.

    Construct via ``from_config_file("execute.toml")`` or
    ``from_config(load_config(...))``.
    """

    def __init__(self, config: ExecuteConfig):
        self._config = config
        _setup_logging(config.logging.level)

        components = build_deribit(
            client_id=config.account.client_id,
            client_secret=config.account.client_secret,
            environment=config.account.environment,
            base_url=config.account.base_url,
        )
        self._market_data = components["market_data"]
        self._order_manager = OrderManager(
            components["executor"],
            exchange_state_map=components["state_map"],
        )

    @classmethod
    def from_config(cls, config: ExecuteConfig) -> "DeribitExecutor":
        return cls(config)

    @classmethod
    def from_config_file(cls, path: str, load_dotenv: bool = True) -> "DeribitExecutor":
        return cls(load_config(path, load_dotenv=load_dotenv))

    def buy(self, symbol: str, qty: float, reduce_only: bool = False) -> ExecutionResult:
        """Buy ``qty`` contracts (min 0.1). Symbol e.g. ``BTC-28MAR26-100000-C``."""
        return self._execute(symbol, qty, "buy", reduce_only, is_close=reduce_only)

    def sell(
        self,
        symbol: str,
        qty: float,
        reduce_only: Optional[bool] = None,
    ) -> ExecutionResult:
        """Sell ``qty`` contracts (min 0.1)."""
        if reduce_only is None:
            reduce_only = self._config.execution.sell_reduce_only
        return self._execute(symbol, qty, "sell", reduce_only, is_close=reduce_only)

    def _execute(
        self,
        symbol: str,
        qty: float,
        side: str,
        reduce_only: bool,
        is_close: bool,
    ) -> ExecutionResult:
        return _run_execution(
            self._config,
            self._order_manager,
            self._market_data,
            symbol,
            qty,
            side,
            reduce_only,
            is_close,
            result_currency="BTC",
        )


class CoincallExecutor:
    """
    Single-leg Coincall option buyer/seller with phased limit execution.

    Prices are USD-denominated. Minimum quantity is 0.01 contracts.
    Symbol format: ``BTCUSD-28MAR26-100000-C``.
    """

    def __init__(self, config: ExecuteConfig):
        self._config = config
        _setup_logging(config.logging.level)

        components = build_coincall(
            api_key=config.account.api_key,
            api_secret=config.account.api_secret,
            environment=config.account.environment,
            base_url=config.account.base_url,
        )
        self._market_data = components["market_data"]
        self._order_manager = OrderManager(
            components["executor"],
            exchange_state_map=components["state_map"],
        )

    @classmethod
    def from_config(cls, config: ExecuteConfig) -> "CoincallExecutor":
        return cls(config)

    @classmethod
    def from_config_file(cls, path: str, load_dotenv: bool = True) -> "CoincallExecutor":
        return cls(load_config(path, load_dotenv=load_dotenv))

    def buy(self, symbol: str, qty: float, reduce_only: bool = False) -> ExecutionResult:
        """Buy ``qty`` contracts (min 0.01). Symbol e.g. ``BTCUSD-28MAR26-100000-C``."""
        return self._execute(symbol, qty, "buy", reduce_only, is_close=reduce_only)

    def sell(
        self,
        symbol: str,
        qty: float,
        reduce_only: Optional[bool] = None,
    ) -> ExecutionResult:
        """Sell ``qty`` contracts (min 0.01)."""
        if reduce_only is None:
            reduce_only = self._config.execution.sell_reduce_only
        return self._execute(symbol, qty, "sell", reduce_only, is_close=reduce_only)

    def _execute(
        self,
        symbol: str,
        qty: float,
        side: str,
        reduce_only: bool,
        is_close: bool,
    ) -> ExecutionResult:
        return _run_execution(
            self._config,
            self._order_manager,
            self._market_data,
            symbol,
            qty,
            side,
            reduce_only,
            is_close,
            result_currency="USD",
        )

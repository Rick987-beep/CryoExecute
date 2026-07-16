"""
Blocking single-leg executors (Deribit and Coincall).

Supports options (phased limits) and futures/perpetuals (limits or
``preset = "market"``). Public ``qty`` is always in base coin (e.g. 0.1 BTC);
adapters convert to exchange units.

Wire-up::

    execute.toml  →  load_config()  →  DeribitExecutor | CoincallExecutor  →  buy() / sell() / close()
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any, List, Optional, Union

from cryoexecute.config import ExecuteConfig, load_config
from cryoexecute.execution.currency import Currency
from cryoexecute.execution.fill_manager import FillManager
from cryoexecute.execution.fill_result import FillResult, FillStatus
from cryoexecute.exchanges.coincall import build_coincall
from cryoexecute.exchanges.deribit import build_deribit
from cryoexecute.instruments import (
    is_derivative,
    is_deribit_inverse,
    normalize_symbol,
    price_currency_for,
)
from cryoexecute.order_manager import OrderManager, OrderPurpose
from cryoexecute.presets import DERIVATIVE_ONLY_PRESETS
from cryoexecute.result import ExecutionResult
from cryoexecute.sizing import exchange_amount_to_base, to_exchange_amount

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
    filled_qty_override: Optional[float] = None,
) -> ExecutionResult:
    leg = result.legs[0] if result.legs else None
    filled_qty = (
        filled_qty_override
        if filled_qty_override is not None
        else (leg.filled_qty if leg else 0.0)
    )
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


def _assert_preset_allowed(config: ExecuteConfig, symbol: str, exchange: str) -> None:
    """Refuse derivative-only presets on options (and document the split)."""
    preset = config.execution.preset
    if not preset or preset not in DERIVATIVE_ONLY_PRESETS:
        return
    if not is_derivative(symbol, exchange=exchange):
        raise ValueError(
            f"preset={preset!r} is only supported for perpetuals/futures, "
            f"not options (got {symbol!r}). "
            f"Use default/fast/patient for options, or perp_default/perp_fast/market "
            f"for derivatives."
        )


def _resolve_exchange_qty(
    exchange: str,
    symbol: str,
    qty_base: float,
    market_data: Any,
) -> float:
    """Convert public base-coin qty to venue amount."""
    if exchange != "deribit" or not is_deribit_inverse(symbol):
        return to_exchange_amount(qty_base, symbol, exchange)

    mark = None
    contract_size = None
    meta = None
    if hasattr(market_data, "get_ticker"):
        ticker = market_data.get_ticker(symbol)
        if ticker:
            mark = float(ticker.get("mark_price") or 0) or None
    if hasattr(market_data, "get_instrument"):
        meta = market_data.get_instrument(symbol)
        if meta:
            contract_size = float(meta.get("contract_size") or 0) or None
            if mark is None:
                # fall back later via orderbook
                pass
    if mark is None:
        ob = None
        if hasattr(market_data, "get_orderbook"):
            ob = market_data.get_orderbook(symbol)
        if ob and ob.get("mark"):
            mark = float(ob["mark"])
    return to_exchange_amount(
        qty_base,
        symbol,
        exchange,
        mark_price=mark,
        contract_size=contract_size,
        instrument_meta=meta,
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
    requested_qty: Optional[float] = None,
    filled_qty_scale: Optional[float] = None,
) -> ExecutionResult:
    """
    Run FillManager for ``qty`` in *exchange* units.

    ``requested_qty`` is the user-facing base-coin size reported on the result.
    ``filled_qty_scale`` if set multiplies exchange fill qty into base coin
    (e.g. 1/mark for inverse USD fills).
    """
    if qty <= 0:
        raise ValueError("qty must be > 0")

    display_qty = requested_qty if requested_qty is not None else qty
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
        "Starting %s %s x %s (exchange_qty=%s, reduce_only=%s, lifecycle=%s)",
        side, display_qty, symbol, qty, reduce_only, lifecycle_id,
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
            symbol, side, display_qty, phases_total, started, str(exc), result_currency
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

    filled_override = None
    if filled_qty_scale is not None and result.legs:
        filled_override = float(result.legs[0].filled_qty) * filled_qty_scale

    return _to_execution_result(
        result,
        symbol,
        side,
        display_qty,
        started,
        default_currency=result_currency,
        filled_qty_override=filled_override,
    )


class DeribitExecutor:
    """
    Single-leg Deribit buyer/seller for options, futures, and perpetuals.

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
        self._executor_adapter = components["executor"]
        self._account = components.get("account")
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
        """Buy ``qty`` in base coin (options: contracts; perps: BTC/ETH)."""
        return self._execute(symbol, qty, "buy", reduce_only, is_close=reduce_only)

    def sell(
        self,
        symbol: str,
        qty: float,
        reduce_only: Optional[bool] = None,
    ) -> ExecutionResult:
        """Sell ``qty`` in base coin."""
        if reduce_only is None:
            reduce_only = self._config.execution.sell_reduce_only
        return self._execute(symbol, qty, "sell", reduce_only, is_close=reduce_only)

    def close(self, symbol: str, qty: Optional[float] = None) -> ExecutionResult:
        """Flatten (or partially reduce) a futures/perp position at the configured preset."""
        symbol = normalize_symbol(symbol, exchange="deribit")
        if self._account is None:
            raise RuntimeError("account manager not available")
        pos = self._account.get_position(symbol)
        if pos is None:
            return _failed_result(
                symbol,
                "sell",
                qty or 0.0,
                0,
                time.time(),
                "no open position",
                price_currency_for(symbol, "deribit"),
            )
        direction = (pos.get("direction") or "").lower()
        side = "sell" if direction in ("buy", "long") else "buy"
        if qty is None:
            if pos.get("size_currency") is not None:
                qty = abs(float(pos["size_currency"]))
            elif is_deribit_inverse(symbol):
                mark = float(pos.get("mark_price") or 0)
                qty = exchange_amount_to_base(
                    abs(float(pos["size"])),
                    symbol,
                    "deribit",
                    mark_price=mark or None,
                )
            else:
                qty = abs(float(pos["size"]))
        return self._execute(symbol, qty, side, reduce_only=True, is_close=True)

    def get_positions(self) -> List[dict]:
        if self._account is None:
            return []
        return self._account.get_positions()

    def get_position(self, symbol: str) -> Optional[dict]:
        if self._account is None:
            return None
        return self._account.get_position(
            normalize_symbol(symbol, exchange="deribit")
        )

    def _execute(
        self,
        symbol: str,
        qty: float,
        side: str,
        reduce_only: bool,
        is_close: bool,
    ) -> ExecutionResult:
        symbol = normalize_symbol(symbol, exchange="deribit")
        _assert_preset_allowed(self._config, symbol, "deribit")
        exchange_qty = _resolve_exchange_qty(
            "deribit", symbol, qty, self._market_data
        )
        result_currency = price_currency_for(symbol, "deribit")
        filled_scale = None
        if is_deribit_inverse(symbol):
            # exchange fills are USD; scale back to approximate base coin
            mark = None
            ticker = (
                self._market_data.get_ticker(symbol)
                if hasattr(self._market_data, "get_ticker")
                else None
            )
            if ticker:
                mark = float(ticker.get("mark_price") or 0) or None
            if mark and mark > 0:
                filled_scale = 1.0 / mark
            logger.info(
                "Deribit inverse size: %.6f base → amount=%.0f USD",
                qty,
                exchange_qty,
            )
        return _run_execution(
            self._config,
            self._order_manager,
            self._market_data,
            symbol,
            exchange_qty,
            side,
            reduce_only,
            is_close,
            result_currency=result_currency,
            requested_qty=qty,
            filled_qty_scale=filled_scale,
        )


class CoincallExecutor:
    """
    Single-leg Coincall buyer/seller for options and linear perpetuals.

    Prices are USD-denominated. Perp symbols: ``BTCUSD`` / ``BTC-PERP``.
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
        self._executor_adapter = components["executor"]
        self._account = components.get("account")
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
        return self._execute(symbol, qty, "buy", reduce_only, is_close=reduce_only)

    def sell(
        self,
        symbol: str,
        qty: float,
        reduce_only: Optional[bool] = None,
    ) -> ExecutionResult:
        if reduce_only is None:
            reduce_only = self._config.execution.sell_reduce_only
        return self._execute(symbol, qty, "sell", reduce_only, is_close=reduce_only)

    def close(self, symbol: str, qty: Optional[float] = None) -> ExecutionResult:
        symbol = normalize_symbol(symbol, exchange="coincall")
        if self._account is None:
            raise RuntimeError("account manager not available")
        pos = None
        for p in self._account.get_positions():
            if p.get("symbol") == symbol:
                pos = p
                break
        if pos is None:
            return _failed_result(
                symbol, "sell", qty or 0.0, 0, time.time(), "no open position", "USD"
            )
        direction = str(pos.get("direction") or "").lower()
        side = "sell" if direction in ("buy", "long", "1") else "buy"
        if qty is None:
            qty = abs(float(pos.get("size_currency") or pos.get("size") or 0))
        return self._execute(symbol, qty, side, reduce_only=True, is_close=True)

    def get_positions(self) -> List[dict]:
        if self._account is None:
            return []
        return self._account.get_positions()

    def _execute(
        self,
        symbol: str,
        qty: float,
        side: str,
        reduce_only: bool,
        is_close: bool,
    ) -> ExecutionResult:
        symbol = normalize_symbol(symbol, exchange="coincall")
        _assert_preset_allowed(self._config, symbol, "coincall")
        exchange_qty = _resolve_exchange_qty(
            "coincall", symbol, qty, self._market_data
        )
        return _run_execution(
            self._config,
            self._order_manager,
            self._market_data,
            symbol,
            exchange_qty,
            side,
            reduce_only,
            is_close,
            result_currency=price_currency_for(symbol, "coincall"),
            requested_qty=qty,
        )

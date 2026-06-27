"""
Blocking single-leg Deribit option executor.

This is the main entry point for external callers.  Wire-up:

    execute.toml  →  load_config()  →  DeribitExecutor  →  buy() / sell()

The executor places limit orders via FillManager, polls until filled or all
phases are exhausted, and returns a typed ExecutionResult.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Optional

from cryoexecute.config import ExecuteConfig, load_config
from cryoexecute.execution.fill_manager import FillManager
from cryoexecute.execution.fill_result import FillResult, FillStatus
from cryoexecute.exchanges.deribit import build_deribit
from cryoexecute.order_manager import OrderManager, OrderPurpose
from cryoexecute.result import ExecutionResult

logger = logging.getLogger(__name__)

# Extra seconds beyond phase sum for grace tick + exchange lag
_TIMEOUT_BUFFER_SEC = 15.0


class DeribitExecutor:
    """
    Single-leg Deribit option buyer/seller with phased limit execution.

    Construct via ``from_config_file("execute.toml")`` or
    ``from_config(load_config(...))``.
    """

    def __init__(self, config: ExecuteConfig):
        self._config = config
        self._profile = config.build_profile()
        self._setup_logging(config.logging.level)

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

    def buy(
        self,
        symbol: str,
        qty: float,
        reduce_only: bool = False,
    ) -> ExecutionResult:
        """
        Buy ``qty`` contracts of ``symbol``.

        Args:
            symbol: Deribit instrument name, e.g. ``BTC-28MAR26-100000-C``.
            qty: Contract size (minimum 0.1 on Deribit).
            reduce_only: Rare for buys; set True only when closing a short.
        """
        return self._execute(
            symbol=symbol,
            qty=qty,
            side="buy",
            reduce_only=reduce_only,
            is_close=reduce_only,
        )

    def sell(
        self,
        symbol: str,
        qty: float,
        reduce_only: Optional[bool] = None,
    ) -> ExecutionResult:
        """
        Sell ``qty`` contracts of ``symbol``.

        Args:
            symbol: Deribit instrument name.
            qty: Contract size (minimum 0.1).
            reduce_only: If True, order only reduces an existing long.
                Defaults to ``execution.sell_reduce_only`` from config.
        """
        if reduce_only is None:
            reduce_only = self._config.execution.sell_reduce_only
        return self._execute(
            symbol=symbol,
            qty=qty,
            side="sell",
            reduce_only=reduce_only,
            is_close=reduce_only,
        )

    def _execute(
        self,
        symbol: str,
        qty: float,
        side: str,
        reduce_only: bool,
        is_close: bool,
    ) -> ExecutionResult:
        if qty <= 0:
            raise ValueError("qty must be > 0")

        lifecycle_id = f"exec-{uuid.uuid4().hex[:12]}"
        direction = "close" if is_close else "open"
        purpose = OrderPurpose.CLOSE_LEG if is_close else OrderPurpose.OPEN_LEG

        mgr = FillManager(
            order_manager=self._order_manager,
            market_data=self._market_data,
            profile=self._profile,
            direction=direction,
        )

        legs = [{"symbol": symbol, "qty": qty, "side": side}]
        started = time.time()
        deadline = started + self._config.total_timeout_sec + _TIMEOUT_BUFFER_SEC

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
            result = self._poll_until_done(mgr, result, deadline)
        except Exception as exc:
            logger.exception("Execution failed for %s", symbol)
            return ExecutionResult(
                status="failed",
                symbol=symbol,
                side=side,
                requested_qty=qty,
                filled_qty=0.0,
                avg_price_btc=None,
                fee_btc=None,
                order_id=None,
                phases_total=len(
                    self._profile.close_phases if is_close
                    else self._profile.open_phases
                ),
                elapsed_sec=time.time() - started,
                error=str(exc),
            )
        finally:
            if (
                result is not None
                and result.status != FillStatus.FILLED
                and self._config.execution.cancel_on_timeout
            ):
                try:
                    mgr.cancel_all()
                except Exception:
                    logger.warning("cancel_all failed for %s", lifecycle_id)

        return self._to_execution_result(result, symbol, side, qty, started)

    def _poll_until_done(
        self,
        mgr: FillManager,
        result: FillResult,
        deadline: float,
    ) -> FillResult:
        poll = self._config.execution.poll_interval_sec
        terminal = {
            FillStatus.FILLED,
            FillStatus.FAILED,
            FillStatus.REFUSED,
        }

        while result.status not in terminal:
            if time.time() >= deadline:
                logger.warning("Execution deadline reached — stopping poll loop")
                break
            time.sleep(poll)
            result = mgr.check()

        return result

    def _to_execution_result(
        self,
        result: FillResult,
        symbol: str,
        side: str,
        requested_qty: float,
        started: float,
    ) -> ExecutionResult:
        leg = result.legs[0] if result.legs else None
        filled_qty = leg.filled_qty if leg else 0.0
        avg_price = None
        fee_btc = None
        order_id = leg.order_id if leg else None

        if leg and leg.fill_price is not None:
            avg_price = float(leg.fill_price.amount)
        if leg and leg.fee is not None:
            fee_btc = float(leg.fee.amount)

        if result.status == FillStatus.FILLED:
            status = "filled"
        elif result.status == FillStatus.REFUSED:
            status = "refused"
        elif filled_qty > 0 and filled_qty < requested_qty:
            status = "partial"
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
            avg_price_btc=avg_price,
            fee_btc=fee_btc,
            order_id=order_id,
            phases_total=result.phase_total,
            elapsed_sec=result.elapsed_seconds or (time.time() - started),
            error=result.error,
        )

    @staticmethod
    def _setup_logging(level: str) -> None:
        logging.basicConfig(
            level=getattr(logging, level, logging.INFO),
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )

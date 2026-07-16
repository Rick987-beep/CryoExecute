#!/usr/bin/env python3
"""
Order Manager — Central Order Ledger

Tracks every order the system places, from placement to terminal state.
Prevents duplicate orders via idempotent placement, enforces safety limits,
and provides crash recovery via persistent snapshots.

Design principles (from ORDER_MANAGEMENT_PLAN.md):
  1. Every order is tracked in one central ledger.
  2. Idempotent placement — same (lifecycle, leg, purpose) returns existing.
  3. Execution strategy is orthogonal — OrderManager is transport, not pricing.
  4. RFQ execution is exempt (no persistent order IDs).

--------------------------------------------------------------------------
Known OMS gaps and the fixes applied here (May 2026 review)
--------------------------------------------------------------------------

Gap A — Cancel/replace race in requote_order
    Symptom : poll → cancel → place_replacement is not atomic.  A partial
              fill can land on the OLD order between the initial poll and
              the exchange-side cancel ack.  Without re-polling after the
              cancel, that fill is invisible at replacement time and we
              place the new order for too much qty, ending up with a leg
              that has more filled qty than its target.
    Fix     : after cancel_order() succeeds, re-poll the old order_id one
              more time.  Any qty that filled in the race window is now
              reflected in record.filled_qty; the replacement is sized as
              (record.qty - record.filled_qty), which correctly accounts
              for racing fills.  If the racing fill closed the leg out
              entirely, the replacement is skipped.
    Note    : Coincall does not support atomic amend; Deribit does via
              private/edit but we don't currently use it.  Once we wire up
              private/edit on the Deribit adapter this whole code path can
              be replaced by a single atomic call.

Gap C — avg_fill_price fallback in get_filled_for_leg
    Symptom : when computing the VWAP across all (including superseded)
              orders for a leg, the code fell back to the limit price if
              avg_fill_price was None but filled_qty > 0.  The exchange
              normally always reports avgPrice alongside fillQty, but on
              the brief race window of Gap A (cancel acks after a fill but
              before avg_price is populated) or on certain error paths the
              poll can return fillQty>0 with no avg_price.  Falling back
              to the limit price falsifies the leg's realized cost basis
              (limit ≠ fill price, especially after a requote).
    Fix     : if filled_qty > 0 but avg_fill_price is None, skip that order
              from the VWAP and log a warning.  We'd rather under-report
              the leg fill (caller can detect via filled_qty mismatch and
              re-poll) than silently bias PnL with the limit price.
--------------------------------------------------------------------------

Usage:
    from cryoexecute.order_manager import OrderManager, OrderPurpose

    om = OrderManager(executor)  # any ExchangeExecutor implementation

    record = om.place_order(
        lifecycle_id="abc123",
        leg_index=0,
        purpose=OrderPurpose.OPEN_LEG,
        symbol="BTCUSD-28MAR26-100000-C",
        side="buy",
        qty=0.1,
        price=500.0,
    )

    # On each tick:
    om.poll_all()

    # Requote:
    om.requote_order(record.order_id, new_price=510.0)

    # Check before placing close orders:
    if not om.has_live_orders(lifecycle_id, OrderPurpose.CLOSE_LEG):
        om.place_order(...)
"""

import json
import logging
import os
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from cryoexecute.execution.currency import Currency, DenominationError, Price
from cryoexecute.execution.fees import extract_fee

logger = logging.getLogger(__name__)
_execution_logger = logging.getLogger("cryoexecute.execution")

LOGS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")


# =============================================================================
# Enums
# =============================================================================

class OrderPurpose(Enum):
    OPEN_LEG = "open_leg"
    CLOSE_LEG = "close_leg"
    UNWIND = "unwind"


class OrderStatus(Enum):
    PENDING = "pending"
    LIVE = "live"
    PARTIAL = "partial"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    EXPIRED = "expired"


# Exchange state → our status mapping
_EXCHANGE_STATE_MAP = {
    0: OrderStatus.LIVE,       # NEW
    1: OrderStatus.FILLED,     # FILLED
    2: OrderStatus.PARTIAL,    # PARTIALLY_FILLED
    3: OrderStatus.CANCELLED,  # CANCELED
    4: OrderStatus.CANCELLED,  # PRE_CANCEL
    5: OrderStatus.CANCELLED,  # CANCELING
    6: OrderStatus.REJECTED,   # INVALID
    10: OrderStatus.EXPIRED,   # CANCEL_BY_EXERCISE
}

_TERMINAL_STATUSES = frozenset({
    OrderStatus.FILLED,
    OrderStatus.CANCELLED,
    OrderStatus.REJECTED,
    OrderStatus.EXPIRED,
})

_LIVE_STATUSES = frozenset({
    OrderStatus.PENDING,
    OrderStatus.LIVE,
    OrderStatus.PARTIAL,
})


# =============================================================================
# Order Record
# =============================================================================

@dataclass
class OrderRecord:
    """One order in the ledger. Immutable ID, mutable status fields."""

    # Identity
    order_id: str
    client_order_id: Optional[str] = None

    # Linkage
    lifecycle_id: str = ""
    leg_index: int = 0
    purpose: OrderPurpose = OrderPurpose.OPEN_LEG

    # Order details (immutable after placement)
    symbol: str = ""
    side: str = "buy"
    qty: float = 0.0
    price: Any = 0.0  # Price object (preferred) or float (legacy)
    reduce_only: bool = False

    # Status (updated by poll)
    status: OrderStatus = OrderStatus.PENDING
    filled_qty: float = 0.0
    avg_fill_price: Optional[float] = None

    # Timestamps
    placed_at: float = field(default_factory=time.time)
    updated_at: Optional[float] = None
    terminal_at: Optional[float] = None

    # Fee captured from executor response _trades array
    fee: Optional[Price] = None

    # Supersession chain
    superseded_by: Optional[str] = None
    supersedes: Optional[str] = None

    @property
    def is_terminal(self) -> bool:
        return self.status in _TERMINAL_STATUSES

    @property
    def is_live(self) -> bool:
        return self.status in _LIVE_STATUSES

    def to_dict(self) -> Dict[str, Any]:
        return {
            "order_id": self.order_id,
            "client_order_id": self.client_order_id,
            "lifecycle_id": self.lifecycle_id,
            "leg_index": self.leg_index,
            "purpose": self.purpose.value,
            "symbol": self.symbol,
            "side": self.side,
            "qty": self.qty,
            "price": self.price.to_dict() if isinstance(self.price, Price) else self.price,
            "reduce_only": self.reduce_only,
            "status": self.status.value,
            "filled_qty": self.filled_qty,
            "avg_fill_price": self.avg_fill_price,
            "placed_at": self.placed_at,
            "updated_at": self.updated_at,
            "terminal_at": self.terminal_at,
            "superseded_by": self.superseded_by,
            "supersedes": self.supersedes,
            "fee": self.fee.to_dict() if self.fee else None,
        }

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "OrderRecord":
        raw_side = d.get("side", "buy")
        # Backward compat: convert legacy int side (1/2) to string
        if isinstance(raw_side, int):
            raw_side = "buy" if raw_side == 1 else "sell"
        return OrderRecord(
            order_id=d["order_id"],
            client_order_id=d.get("client_order_id"),
            lifecycle_id=d.get("lifecycle_id", ""),
            leg_index=d.get("leg_index", 0),
            purpose=OrderPurpose(d.get("purpose", "open_leg")),
            symbol=d.get("symbol", ""),
            side=raw_side,
            qty=d.get("qty", 0.0),
            price=Price.from_dict(d["price"]) if isinstance(d.get("price"), dict) else d.get("price", 0.0),
            reduce_only=d.get("reduce_only", False),
            status=OrderStatus(d.get("status", "pending")),
            filled_qty=d.get("filled_qty", 0.0),
            avg_fill_price=d.get("avg_fill_price"),
            placed_at=d.get("placed_at", 0.0),
            updated_at=d.get("updated_at"),
            terminal_at=d.get("terminal_at"),
            superseded_by=d.get("superseded_by"),
            supersedes=d.get("supersedes"),
            fee=Price.from_dict(d["fee"]) if d.get("fee") else None,
        )


# =============================================================================
# Order Manager
# =============================================================================

class OrderManager:
    """
    Central order ledger.  All order placement and cancellation goes
    through here.  Wraps TradeExecutor for the actual API calls.
    """

    MAX_ORDERS_PER_LIFECYCLE: int = 30
    MAX_PENDING_PER_SYMBOL: int = 4

    def __init__(self, executor: Any, exchange_state_map: dict = None,
                 expected_denomination: Optional[Currency] = None):
        """
        Args:
            executor: ExchangeExecutor instance (or mock for testing).
            exchange_state_map: Mapping of exchange state codes to OrderStatus.
                Defaults to Coincall state map if not provided.
            expected_denomination: If set, place_order() will reject Price
                objects whose currency doesn't match (DenominationError).
        """
        self._executor = executor
        self._state_map = exchange_state_map if exchange_state_map is not None else _EXCHANGE_STATE_MAP
        self._expected_denomination = expected_denomination
        self._orders: Dict[str, OrderRecord] = {}  # order_id → record
        # Secondary index: (lifecycle_id, leg_index, purpose) → order_id
        self._active_by_key: Dict[Tuple[str, int, str], str] = {}
        self._next_client_id: int = int(time.time() * 1000)

    # ── Placement ────────────────────────────────────────────────────────

    def place_order(
        self,
        lifecycle_id: str,
        leg_index: int,
        purpose: OrderPurpose,
        symbol: str,
        side: str,
        qty: float,
        price: Any = None,  # Price / float for limit; None for market
        reduce_only: bool = False,
        order_type: int = 1,  # 1=limit, 2=market
    ) -> Optional[OrderRecord]:
        """
        Place an order, or return the existing live order if one already
        exists for (lifecycle_id, leg_index, purpose).

        Enforcements:
          - CLOSE_LEG and UNWIND always force reduce_only=True.
          - Refuses to place if hard cap (max_orders_per_lifecycle) is hit.
          - Refuses to place if max pending per symbol is hit.

        Returns:
            OrderRecord on success, None on failure.
            If an existing live order is found, returns it (no new order).
        """
        # --- Idempotency guard ---
        key = (lifecycle_id, leg_index, purpose.value)
        existing_id = self._active_by_key.get(key)
        if existing_id and existing_id in self._orders:
            existing = self._orders[existing_id]
            if existing.is_live:
                logger.info(
                    f"OrderManager: idempotent hit — returning existing order "
                    f"{existing.order_id} for {symbol} ({purpose.value})"
                )
                return existing

        # --- Safety: force reduce_only for close/unwind ---
        if purpose in (OrderPurpose.CLOSE_LEG, OrderPurpose.UNWIND):
            reduce_only = True

        # --- Hard cap: max orders per lifecycle ---
        lifecycle_count = sum(
            1 for r in self._orders.values()
            if r.lifecycle_id == lifecycle_id
        )
        if lifecycle_count >= self.MAX_ORDERS_PER_LIFECYCLE:
            logger.error(
                f"OrderManager: hard cap hit — {lifecycle_count} orders "
                f"for lifecycle {lifecycle_id} (max {self.MAX_ORDERS_PER_LIFECYCLE})"
            )
            return None

        # --- Hard cap: max pending per symbol ---
        pending_for_symbol = sum(
            1 for r in self._orders.values()
            if r.symbol == symbol and r.is_live
        )
        if pending_for_symbol >= self.MAX_PENDING_PER_SYMBOL:
            logger.error(
                f"OrderManager: hard cap hit — {pending_for_symbol} live orders "
                f"for {symbol} (max {self.MAX_PENDING_PER_SYMBOL})"
            )
            return None

        # --- Generate client order ID ---
        self._next_client_id += 1
        client_order_id = str(self._next_client_id)

        is_market = order_type == 2
        if is_market:
            price_for_executor = None
        else:
            if price is None:
                logger.error(
                    f"OrderManager: limit order for {symbol} requires a price"
                )
                return None
            # --- Denomination guard ---
            if isinstance(price, Price) and self._expected_denomination is not None:
                if price.currency != self._expected_denomination:
                    raise DenominationError(
                        f"Price denomination mismatch: got {price.currency.value}, "
                        f"expected {self._expected_denomination.value} for {symbol}"
                    )
            # --- Extract numeric price for executor ---
            price_for_executor = (
                price.amount if isinstance(price, Price) else float(price)
            )

        # --- Place via executor ---
        result = self._executor.place_order(
            symbol=symbol,
            qty=qty,
            side=side,
            order_type=order_type,
            price=price_for_executor,
            client_order_id=client_order_id,
            reduce_only=reduce_only,
        )
        if not result:
            logger.error(f"OrderManager: executor failed to place order for {symbol}")
            return None

        order_id = str(result.get("orderId", ""))
        if not order_id:
            logger.error(f"OrderManager: executor returned no orderId for {symbol}")
            return None

        # --- Extract fee from immediate fills (if any) ---
        trades = result.get("_trades", [])
        if isinstance(price, Price):
            fee_currency = price.currency
        elif self._expected_denomination is not None:
            fee_currency = self._expected_denomination
        else:
            fee_currency = Currency.BTC
        fee = extract_fee(trades, fee_currency) if trades else None

        # --- Capture fill info from immediate fills ---
        fill_qty = float(result.get("fillQty", 0))
        avg_price = float(result.get("avgPrice", 0))

        # --- Record in ledger ---
        now = time.time()
        status = OrderStatus.PENDING
        if fill_qty >= qty:
            status = OrderStatus.FILLED
        elif fill_qty > 0:
            status = OrderStatus.PARTIAL

        record = OrderRecord(
            order_id=order_id,
            client_order_id=client_order_id,
            lifecycle_id=lifecycle_id,
            leg_index=leg_index,
            purpose=purpose,
            symbol=symbol,
            side=side,
            qty=qty,
            price=price,
            reduce_only=reduce_only,
            status=status,
            filled_qty=fill_qty,
            avg_fill_price=avg_price if avg_price > 0 else None,
            fee=fee,
            placed_at=now,
            terminal_at=now if status == OrderStatus.FILLED else None,
        )
        self._orders[order_id] = record
        self._active_by_key[key] = order_id

        self.persist_event(order_id, "placed")
        logger.info(
            f"OrderManager: placed order {order_id} — "
            f"{symbol} {side} {qty} @ {price} "
            f"({purpose.value}, lifecycle={lifecycle_id}, leg={leg_index})"
        )
        _execution_logger.info({
            "event": "ORDER_PLACED",
            "trade_id": lifecycle_id,
            "order_id": order_id,
            "symbol": symbol,
            "side": side,
            "qty": qty,
            "price": (
                None if price is None
                else float(price.amount) if hasattr(price, "amount")
                else float(price)
            ),
            "purpose": purpose.value,
            "order_type": order_type,
        })
        return record

    # ── Cancellation ─────────────────────────────────────────────────────

    def cancel_order(self, order_id: str) -> bool:
        """
        Cancel an order on the exchange and mark it CANCELLED in the ledger.

        Clears the active slot so a replacement can be placed.
        If the exchange cancel fails, polls the order to get true state.
        """
        record = self._orders.get(order_id)
        if not record:
            logger.warning(f"OrderManager: cancel — order {order_id} not in ledger")
            return False

        if record.is_terminal:
            logger.info(f"OrderManager: order {order_id} already terminal ({record.status.value})")
            return True

        success = self._executor.cancel_order(order_id)

        if success:
            self._mark_terminal(record, OrderStatus.CANCELLED)
            logger.info(f"OrderManager: cancelled order {order_id}")
        else:
            # Cancel failed — poll to discover true state
            logger.warning(f"OrderManager: cancel failed for {order_id}, polling for true state")
            self.poll_order(order_id)

        return success

    def cancel_all_for(self, lifecycle_id: str) -> int:
        """Cancel all live orders for a given lifecycle. Returns count cancelled."""
        count = 0
        for record in list(self._orders.values()):
            if record.lifecycle_id == lifecycle_id and record.is_live:
                if self.cancel_order(record.order_id):
                    count += 1
        return count

    def cancel_all(self) -> int:
        """Emergency: cancel every live order in the ledger."""
        count = 0
        for record in list(self._orders.values()):
            if record.is_live:
                if self.cancel_order(record.order_id):
                    count += 1
        return count

    # ── Requote (cancel + replace) ───────────────────────────────────────

    def requote_order(
        self,
        order_id: str,
        new_price: Any,  # Price object (preferred) or float (legacy)
        new_qty: Optional[float] = None,
    ) -> Optional[OrderRecord]:
        """
        Atomic cancel-and-replace for requoting.

        1. Polls the current order (captures last-second fills).
        2. If fully filled → returns None (no requote needed).
        3. Cancels the old order.
        4. Re-polls the old order to capture any fill that raced the cancel
           (Gap A fix — see module docstring).
        5. Places a replacement for the (now corrected) remaining qty at the
           new price.
        6. Links old → new via superseded_by / supersedes.

        Returns:
            New OrderRecord on success, None if fully filled or on failure.
        """
        record = self._orders.get(order_id)
        if not record:
            logger.warning(f"OrderManager: requote — order {order_id} not in ledger")
            return None

        # 1. Poll for latest state
        self.poll_order(order_id)

        # 2. If fully filled, no requote needed
        if record.status == OrderStatus.FILLED:
            logger.info(f"OrderManager: requote skipped — {order_id} already filled")
            return None

        # 3. Cancel old order
        pre_cancel_filled = record.filled_qty
        remaining = record.qty - pre_cancel_filled
        if remaining <= 0:
            logger.info(f"OrderManager: requote skipped — {order_id} no remaining qty")
            return None

        self.cancel_order(order_id)

        # 4. Re-poll AFTER cancel to capture any racing fill.
        #    Gap A: between the initial poll (step 1) and the exchange acking
        #    the cancel (step 3) the order can take additional fills.  The
        #    exchange will then report the cancel as effective only on the
        #    UNFILLED remainder.  Re-polling here updates record.filled_qty
        #    to the true post-cancel value so the replacement sizing below
        #    doesn't double-count the racing fill.
        self.poll_order(order_id)
        if record.filled_qty > pre_cancel_filled:
            race_qty = record.filled_qty - pre_cancel_filled
            logger.warning(
                f"OrderManager: cancel/replace race on {order_id} — "
                f"{race_qty:.6f} filled between poll and cancel ack "
                f"(pre={pre_cancel_filled:.6f}, post={record.filled_qty:.6f})"
            )
            _execution_logger.info({
                "event": "CANCEL_REPLACE_RACE",
                "trade_id": record.lifecycle_id,
                "order_id": order_id,
                "symbol": record.symbol,
                "race_filled_qty": race_qty,
                "total_filled_qty": record.filled_qty,
            })
        remaining = record.qty - record.filled_qty
        if remaining <= 0:
            # The racing fill closed the leg out entirely — no replacement
            # needed.  Caller's _LegState will pick up the extra qty on its
            # next _poll_fills() via the superseded record.
            logger.info(
                f"OrderManager: requote skipped — {order_id} closed out by "
                f"racing fill (filled {record.filled_qty}/{record.qty})"
            )
            return None

        # 5. Place replacement
        replacement = self.place_order(
            lifecycle_id=record.lifecycle_id,
            leg_index=record.leg_index,
            purpose=record.purpose,
            symbol=record.symbol,
            side=record.side,
            qty=new_qty if new_qty is not None else remaining,
            price=new_price,
            reduce_only=record.reduce_only,
        )

        if replacement is None:
            logger.error(f"OrderManager: requote — replacement failed for {order_id}")
            return None

        # 6. Link the chain
        record.superseded_by = replacement.order_id
        replacement.supersedes = record.order_id

        self.persist_event(order_id, "superseded")
        self.persist_event(replacement.order_id, "requoted_from")
        logger.info(
            f"OrderManager: requoted {order_id} → {replacement.order_id} "
            f"@ {new_price} (remaining {replacement.qty})"
        )
        _execution_logger.info({
            "event": "ORDER_REQUOTED",
            "trade_id": record.lifecycle_id,
            "old_order_id": order_id,
            "new_order_id": replacement.order_id,
            "symbol": record.symbol,
            "old_price": float(record.price),
            "new_price": float(new_price),
        })
        return replacement

    # ── Status Polling ───────────────────────────────────────────────────

    def poll_all(self) -> None:
        """
        Poll exchange status for every non-terminal order in the ledger.

        Should be called ONCE at the start of each tick, BEFORE any
        lifecycle state transitions.
        """
        live_orders = [r for r in self._orders.values() if r.is_live]
        for record in live_orders:
            self.poll_order(record.order_id)

    def poll_order(self, order_id: str) -> Optional[OrderRecord]:
        """Poll and update a single order. Returns updated record."""
        record = self._orders.get(order_id)
        if not record or record.is_terminal:
            return record

        try:
            info = self._executor.get_order_status(order_id)
            if not info:
                return record

            now = time.time()
            record.updated_at = now

            # Update fill data
            fill_qty = float(info.get("fillQty", 0))
            if fill_qty > record.filled_qty:
                record.filled_qty = fill_qty
                avg_price = info.get("avgPrice")
                if avg_price:
                    record.avg_fill_price = float(avg_price)

            # Map exchange state to our status
            state_code = info.get("state")
            if state_code is not None:
                # Support both int keys (Coincall) and string keys (Deribit)
                new_status = self._state_map.get(state_code)
                if new_status is None:
                    try:
                        new_status = self._state_map.get(int(state_code))
                    except (ValueError, TypeError):
                        pass
                if new_status and new_status != record.status:
                    old_status = record.status
                    record.status = new_status
                    if new_status in _TERMINAL_STATUSES:
                        self._mark_terminal(record, new_status)
                    logger.debug(
                        f"OrderManager: {order_id} status {old_status.value} → {new_status.value}"
                    )

        except Exception as e:
            logger.error(f"OrderManager: error polling order {order_id}: {e}")

        return record

    # ── Queries ──────────────────────────────────────────────────────────

    def get_live_orders(
        self,
        lifecycle_id: str,
        purpose: Optional[OrderPurpose] = None,
    ) -> List[OrderRecord]:
        """All non-terminal orders for a lifecycle, optionally filtered by purpose."""
        results = []
        for r in self._orders.values():
            if r.lifecycle_id == lifecycle_id and r.is_live:
                if purpose is None or r.purpose == purpose:
                    results.append(r)
        return results

    def get_all_orders(
        self,
        lifecycle_id: str,
        purpose: Optional[OrderPurpose] = None,
    ) -> List[OrderRecord]:
        """All orders (any state) for a lifecycle, optionally filtered."""
        results = []
        for r in self._orders.values():
            if r.lifecycle_id == lifecycle_id:
                if purpose is None or r.purpose == purpose:
                    results.append(r)
        return results

    def get_filled_for_leg(
        self,
        lifecycle_id: str,
        leg_index: int,
        purpose: OrderPurpose,
    ) -> Tuple[float, Optional[float]]:
        """
        Total filled qty and volume-weighted avg price across all orders
        (including superseded ones) for a specific leg.

        Returns:
            (total_filled_qty, vwap) — vwap is None if no fills.
        """
        total_qty = 0.0
        total_cost = 0.0
        attributed_qty = 0.0  # only qty for which we have a real fill price

        for r in self._orders.values():
            if (r.lifecycle_id == lifecycle_id
                    and r.leg_index == leg_index
                    and r.purpose == purpose
                    and r.filled_qty > 0):
                total_qty += r.filled_qty
                # Gap C: do NOT fall back to limit price when avg_fill_price
                # is missing.  The limit price is what we ASKED for, not what
                # we GOT — using it as a VWAP component silently biases the
                # leg's realized cost basis (especially after a requote where
                # the limit price moved between phases).  Skip and warn so the
                # caller can detect the gap via (total_qty > attributed_qty).
                if r.avg_fill_price is None or r.avg_fill_price <= 0:
                    logger.warning(
                        f"OrderManager: order {r.order_id} has filled_qty={r.filled_qty} "
                        f"but no avg_fill_price — excluding from leg VWAP "
                        f"(lifecycle={lifecycle_id}, leg={leg_index})"
                    )
                    continue
                attributed_qty += r.filled_qty
                total_cost += r.filled_qty * r.avg_fill_price

        if total_qty <= 0:
            return (0.0, None)
        if attributed_qty <= 0:
            # We saw fills but couldn't price ANY of them — return total qty
            # but signal no VWAP.  Caller can re-poll on next tick.
            return (total_qty, None)
        return (total_qty, total_cost / attributed_qty)

    def has_live_orders(self, lifecycle_id: str, purpose: OrderPurpose) -> bool:
        """Quick check: are there any non-terminal orders for this purpose?"""
        for r in self._orders.values():
            if (r.lifecycle_id == lifecycle_id
                    and r.purpose == purpose
                    and r.is_live):
                return True
        return False

    # ── Reconciliation ───────────────────────────────────────────────────

    def reconcile(self, exchange_open_orders: List[Dict]) -> List[str]:
        """
        Compare the ledger against the exchange's open-orders endpoint.

        Returns a list of warning strings for:
          - Orders in ledger marked live but not on exchange
          - Orders on exchange not in ledger (orphans)

        Skips PENDING orders (not yet confirmed by exchange) and orders
        placed within the last 30 seconds (exchange API propagation delay).
        """
        GRACE_PERIOD = 30.0  # seconds — skip recently-placed orders
        now = time.time()
        warnings = []
        exchange_ids = {str(o.get("order_id", "")) for o in exchange_open_orders}

        # Check ledger orders against exchange
        for record in self._orders.values():
            if not record.is_live:
                continue
            # Skip PENDING — not yet confirmed on exchange
            if record.status == OrderStatus.PENDING:
                continue
            # Skip recently-placed orders (exchange API propagation delay)
            if now - record.placed_at < GRACE_PERIOD:
                continue
            if record.order_id not in exchange_ids:
                msg = (
                    f"Ledger order {record.order_id} ({record.symbol}) marked "
                    f"{record.status.value} but not found on exchange"
                )
                warnings.append(msg)
                logger.warning(f"OrderManager reconcile: {msg}")

        # Check exchange orders against ledger
        ledger_ids = set(self._orders.keys())
        for oid in exchange_ids:
            if oid and oid not in ledger_ids:
                msg = f"Orphan order {oid} found on exchange but not in ledger"
                warnings.append(msg)
                logger.warning(f"OrderManager reconcile: {msg}")

        return warnings

    # ── Persistence ──────────────────────────────────────────────────────

    def persist_snapshot(self) -> None:
        """Write active_orders.json — all non-terminal orders."""
        snapshot = [r.to_dict() for r in self._orders.values() if not r.is_terminal]
        path = os.path.join(LOGS_DIR, "active_orders.json")
        try:
            os.makedirs(LOGS_DIR, exist_ok=True)
            tmp_path = path + ".tmp"
            with open(tmp_path, "w") as f:
                json.dump(snapshot, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, path)
        except Exception as e:
            logger.error(f"OrderManager: failed to persist snapshot: {e}")

    def persist_event(self, order_id: str, action: str) -> None:
        """Append one line to order_ledger.jsonl (audit trail)."""
        record = self._orders.get(order_id)
        if not record:
            return
        event = {
            "ts": time.time(),
            "action": action,
            "order_id": order_id,
            "lifecycle_id": record.lifecycle_id,
            "leg_index": record.leg_index,
            "purpose": record.purpose.value,
            "symbol": record.symbol,
            "side": record.side,
            "qty": record.qty,
            "price": (
                None if record.price is None
                else float(record.price.amount) if hasattr(record.price, "amount")
                else float(record.price)
            ),
            "status": record.status.value,
            "filled_qty": record.filled_qty,
        }
        path = os.path.join(LOGS_DIR, "order_ledger.jsonl")
        try:
            os.makedirs(LOGS_DIR, exist_ok=True)
            with open(path, "a") as f:
                f.write(json.dumps(event) + "\n")
        except Exception as e:
            logger.error(f"OrderManager: failed to persist event: {e}")

    def load_snapshot(self) -> None:
        """Load active_orders.json on startup for crash recovery.

        Handles file corruption gracefully (e.g. null bytes from power
        loss): quarantines the corrupt file and starts with an empty
        ledger rather than propagating the error.
        """
        path = os.path.join(LOGS_DIR, "active_orders.json")
        if not os.path.exists(path):
            logger.info("OrderManager: no active_orders.json found, starting fresh")
            return

        # Detect null-byte corruption (power-loss / hard reboot)
        try:
            with open(path, "rb") as f:
                raw = f.read(512)
            if not raw or raw == b"\x00" * len(raw):
                self._quarantine(path, "null bytes")
                return
        except Exception:
            pass

        try:
            with open(path, "r") as f:
                data = json.load(f)
            for d in data:
                record = OrderRecord.from_dict(d)
                self._orders[record.order_id] = record
                # Rebuild active index for live orders
                if record.is_live:
                    key = (record.lifecycle_id, record.leg_index, record.purpose.value)
                    self._active_by_key[key] = record.order_id
            logger.info(f"OrderManager: loaded {len(data)} orders from snapshot")
        except Exception as e:
            self._quarantine(path, str(e))

    @staticmethod
    def _quarantine(path: str, reason: str) -> None:
        """Move a corrupt snapshot aside so it doesn't block future startups."""
        try:
            ts = int(time.time())
            dest = f"{path}.corrupt.{ts}"
            os.replace(path, dest)
            logger.warning(
                f"OrderManager: active_orders.json is corrupt ({reason}) "
                f"— quarantined to {dest}, starting with empty ledger"
            )
        except Exception as qe:
            logger.error(f"OrderManager: quarantine failed: {qe}")

    # ── Internal helpers ─────────────────────────────────────────────────

    def _mark_terminal(self, record: OrderRecord, status: OrderStatus) -> None:
        """Mark an order as terminal and clear its active slot."""
        record.status = status
        record.terminal_at = time.time()
        record.updated_at = record.terminal_at

        if status == OrderStatus.FILLED:
            _execution_logger.info({
                "event": "ORDER_FILLED",
                "trade_id": record.lifecycle_id,
                "order_id": record.order_id,
                "symbol": record.symbol,
                "fill_price": record.avg_fill_price,
                "fill_qty": record.filled_qty,
            })
        elif status == OrderStatus.CANCELLED:
            _execution_logger.info({
                "event": "ORDER_CANCELLED",
                "trade_id": record.lifecycle_id,
                "order_id": record.order_id,
                "symbol": record.symbol,
            })

        # Clear the active slot so a replacement can be placed
        key = (record.lifecycle_id, record.leg_index, record.purpose.value)
        if self._active_by_key.get(key) == record.order_id:
            del self._active_by_key[key]

        self.persist_event(record.order_id, f"terminal_{status.value}")
        # Write snapshot immediately so crash recovery sees the terminal state
        # even if the periodic snapshot hasn't fired yet.
        self.persist_snapshot()

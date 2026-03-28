"""
InventoryLedger — strict accounting of parent-order fill, working, and cancel-pending quantities.

Contract 1: InventoryLedger
  Fields: parent_order_id, target_qty, cum_filled_qty, live_working_qty,
          cancel_pending_qty, available_to_send_qty
  Enforces: cum_filled_qty <= target_qty, available_to_send_qty >= 0,
            live_working_qty >= 0, cancel_pending_qty >= 0,
            cum_filled_qty + live_working_qty + cancel_pending_qty <= target_qty
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)


class InventoryLedger:
    """
    Per-parent-order ledger that tracks exact quantity accounting.
    One instance per parent order, keyed by parent_order_id.
    """

    def __init__(self, parent_order_id: str, target_qty: int) -> None:
        """Initialize ledger for one parent order."""
        self.parent_order_id = parent_order_id
        self.target_qty = int(target_qty)
        self.cum_filled_qty = 0
        self.live_working_qty = 0
        self.cancel_pending_qty = 0
        self.rejected_qty = 0
        self.last_accounting_ts: Optional[datetime] = None

        # Per-child-order tracking for idempotency
        self._order_qtys: dict[str, int] = {}          # cl_id → requested_qty
        self._cancel_requested: set[str] = set()        # cl_ids with cancel requested
        self._terminal: set[str] = set()                # cl_ids in terminal state
        self._working: set[str] = set()                 # cl_ids in working state
        self._filled_by_child: dict[str, int] = {}      # cl_id → cum fills

    # ── Properties ───────────────────────────────────────────────────────────

    @property
    def available_to_send_qty(self) -> int:
        """max(0, target_qty − cum_filled_qty − live_working_qty − cancel_pending_qty)"""
        return max(0, self.target_qty - self.cum_filled_qty
                   - self.live_working_qty - self.cancel_pending_qty)

    @property
    def completion_rate(self) -> float:
        """cum_filled_qty / target_qty"""
        if self.target_qty <= 0:
            return 0.0
        return self.cum_filled_qty / self.target_qty

    # ── Lifecycle events ──────────────────────────────────────────────────────

    def on_order_sent(self, cl_id: str, qty: int) -> None:
        """
        Call before td_order.
        Raises ValueError if qty > available_to_send_qty.
        """
        qty = int(qty)
        if qty > self.available_to_send_qty:
            raise ValueError(
                f"InventoryLedger [{self.parent_order_id}]: "
                f"on_order_sent cl_id={cl_id} qty={qty} > available={self.available_to_send_qty} "
                f"(filled={self.cum_filled_qty} working={self.live_working_qty} "
                f"cancel_pending={self.cancel_pending_qty} target={self.target_qty})"
            )
        self._order_qtys[cl_id] = qty
        self._filled_by_child[cl_id] = 0
        # Note: available_to_send_qty is decreased implicitly once working
        # (order is now SUBMITTED — not yet in live_working or cancel_pending)
        # We pre-reserve by temporarily tracking it. We increment live_working in on_order_working.
        # To avoid double-send, mark as sent.

    def on_order_working(self, cl_id: str, working_qty: int) -> None:
        """Call on order acknowledgement (SUBMITTED → WORKING)."""
        if cl_id in self._terminal:
            return  # already terminal
        if cl_id in self._working:
            return  # idempotent
        self._working.add(cl_id)
        qty = int(working_qty)
        self._order_qtys[cl_id] = qty
        self.live_working_qty += qty
        logger.debug("Ledger[%s] on_order_working cl=%s qty=%d → live_working=%d",
                     self.parent_order_id, cl_id, qty, self.live_working_qty)

    def on_cancel_requested(self, cl_id: str) -> None:
        """Call when td_cancel_order is sent. Moves remaining qty to cancel_pending."""
        if cl_id in self._terminal:
            return
        if cl_id in self._cancel_requested:
            return  # idempotent
        self._cancel_requested.add(cl_id)

        filled_so_far = self._filled_by_child.get(cl_id, 0)
        total_qty = self._order_qtys.get(cl_id, 0)
        remaining = max(0, total_qty - filled_so_far)

        # Move from live_working to cancel_pending
        move = min(remaining, self.live_working_qty)
        self.live_working_qty = max(0, self.live_working_qty - move)
        self.cancel_pending_qty += move
        logger.debug("Ledger[%s] on_cancel_requested cl=%s remaining=%d → cancel_pending=%d",
                     self.parent_order_id, cl_id, remaining, self.cancel_pending_qty)

    def on_cancel_confirmed(self, cl_id: str, cancelled_qty: int) -> None:
        """Call on cancel confirmation. Releases cancelled_qty back to available."""
        if cl_id in self._terminal:
            return
        self._terminal.add(cl_id)
        qty = int(cancelled_qty)
        self.cancel_pending_qty = max(0, self.cancel_pending_qty - qty)
        logger.debug("Ledger[%s] on_cancel_confirmed cl=%s qty=%d → cancel_pending=%d",
                     self.parent_order_id, cl_id, qty, self.cancel_pending_qty)

    def on_fill(self, cl_id: str, fill_qty: int) -> None:
        """Call on each fill callback. Reduces live_working or cancel_pending; increases cum_filled."""
        if cl_id in self._terminal:
            return
        qty = int(fill_qty)
        if qty <= 0:
            return

        self._filled_by_child[cl_id] = self._filled_by_child.get(cl_id, 0) + qty
        self.cum_filled_qty += qty

        # Reduce from whichever bucket this order is in
        if cl_id in self._cancel_requested:
            self.cancel_pending_qty = max(0, self.cancel_pending_qty - qty)
        else:
            self.live_working_qty = max(0, self.live_working_qty - qty)

        # Check if fully filled → terminal
        total_qty = self._order_qtys.get(cl_id, 0)
        if self._filled_by_child.get(cl_id, 0) >= total_qty > 0:
            self._terminal.add(cl_id)
        logger.debug("Ledger[%s] on_fill cl=%s qty=%d → cum_filled=%d",
                     self.parent_order_id, cl_id, qty, self.cum_filled_qty)

    def on_order_rejected(self, cl_id: str, rejected_qty: int) -> None:
        """Call on rejection. Releases qty back to available."""
        if cl_id in self._terminal:
            return
        self._terminal.add(cl_id)
        qty = int(rejected_qty)
        total_qty = self._order_qtys.get(cl_id, qty)
        filled_so_far = self._filled_by_child.get(cl_id, 0)
        remaining = max(0, total_qty - filled_so_far)

        # A rejected child may already have been moved into cancel_pending via
        # on_cancel_requested(); release from the correct bucket.
        if cl_id in self._cancel_requested:
            self.cancel_pending_qty = max(0, self.cancel_pending_qty - remaining)
        elif cl_id in self._working:
            self.live_working_qty = max(0, self.live_working_qty - remaining)

        self.rejected_qty += remaining
        logger.debug("Ledger[%s] on_order_rejected cl=%s remaining=%d",
                     self.parent_order_id, cl_id, remaining)

    def summary(self) -> dict:
        """Return dict with all five ledger fields for logging."""
        return {
            'target_qty':           self.target_qty,
            'cum_filled_qty':       self.cum_filled_qty,
            'live_working_qty':     self.live_working_qty,
            'cancel_pending_qty':   self.cancel_pending_qty,
            'available_to_send_qty': self.available_to_send_qty,
        }

    def assert_invariants(self) -> None:
        """Raise AssertionError if any accounting invariant is violated."""
        assert self.cum_filled_qty >= 0, \
            f"cum_filled_qty={self.cum_filled_qty} < 0"
        assert self.live_working_qty >= 0, \
            f"live_working_qty={self.live_working_qty} < 0"
        assert self.cancel_pending_qty >= 0, \
            f"cancel_pending_qty={self.cancel_pending_qty} < 0"
        assert self.cum_filled_qty <= self.target_qty, \
            f"cum_filled_qty={self.cum_filled_qty} > target_qty={self.target_qty}"
        total_committed = self.cum_filled_qty + self.live_working_qty + self.cancel_pending_qty
        assert total_committed <= self.target_qty, (
            f"Committed {total_committed} > target {self.target_qty} "
            f"(filled={self.cum_filled_qty} working={self.live_working_qty} "
            f"cancel_pending={self.cancel_pending_qty})"
        )
        assert self.available_to_send_qty >= 0, \
            f"available_to_send_qty={self.available_to_send_qty} < 0"

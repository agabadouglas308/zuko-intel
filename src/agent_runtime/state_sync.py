"""
StateSyncService — tracks the delivery state of consequential messages.

Problem (from the Jan 2026 defence review):
If the link drops mid-approval, ground and drone can end up with
mismatched beliefs. Ground thinks a mission was approved; the drone
never received the approval and never executed.

Solution:
Every consequential message carries a sync_id. The drone acks it. Ground
keeps a pending_acks log. On reconnect, ground pulls the drone's local
sync log and reconciles.

Authoritative roles (CAP theorem answer):
- Ground is authoritative for APPROVAL decisions.
- Drone is authoritative for EXECUTION records.
- Reconciliation is deterministic: for each sync_id, exactly one of
  {delivered_and_executed, delivered_not_executed, not_delivered}.

This module is pure. It does not touch the transport. The caller is
responsible for wrapping the envelope and sending it.
"""

import logging
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional

logger = logging.getLogger("agent.sync")


class SyncState(str, Enum):
    PENDING = "pending"                   # sent, no ack yet
    DELIVERED = "delivered"               # acked by drone
    NOT_DELIVERED = "not_delivered"       # reconciler confirmed drone never saw it
    DELIVERED_NOT_EXECUTED = "delivered_not_executed"   # acked but drone reports not executed
    EXECUTED = "executed"                 # confirmed executed by drone


@dataclass
class SyncRecord:
    sync_id: str
    kind: str                  # approval | command | control | audit
    mission_id: Optional[str] = None
    payload_summary: Optional[str] = None
    sent_at: float = field(default_factory=time.time)
    acked_at: Optional[float] = None
    state: SyncState = SyncState.PENDING
    notes: str = ""


class StateSyncService:
    def __init__(self, max_records: int = 10000):
        self._records: Dict[str, SyncRecord] = {}
        self._max_records = max_records

    # ------------------------------------------------------------------
    # Ground side: creating and tracking
    # ------------------------------------------------------------------
    def create_sync_id(self) -> str:
        return uuid.uuid4().hex

    def register_sent(
        self,
        kind: str,
        mission_id: Optional[str] = None,
        payload_summary: Optional[str] = None,
        sync_id: Optional[str] = None,
    ) -> SyncRecord:
        sid = sync_id or self.create_sync_id()
        rec = SyncRecord(
            sync_id=sid,
            kind=kind,
            mission_id=mission_id,
            payload_summary=payload_summary,
            state=SyncState.PENDING,
        )
        self._records[sid] = rec
        self._prune()
        return rec

    def mark_acked(self, sync_id: str, executed: bool = True) -> Optional[SyncRecord]:
        rec = self._records.get(sync_id)
        if not rec:
            return None
        rec.acked_at = time.time()
        rec.state = SyncState.EXECUTED if executed else SyncState.DELIVERED_NOT_EXECUTED
        return rec

    # ------------------------------------------------------------------
    # Reconciliation
    # ------------------------------------------------------------------
    def reconcile(self, drone_sync_log: Dict[str, Dict]) -> Dict[str, List[str]]:
        """
        Given the drone's local log of sync_ids it has executed, update
        ground records.

        drone_sync_log format:
            { sync_id: {"executed": bool, "acked_at": float} }

        Returns a summary:
            {
              "delivered_and_executed": [sync_id, ...],
              "delivered_not_executed": [sync_id, ...],
              "not_delivered": [sync_id, ...],
            }
        """
        summary = {
            "delivered_and_executed": [],
            "delivered_not_executed": [],
            "not_delivered": [],
        }

        for sid, rec in self._records.items():
            if rec.state in (SyncState.EXECUTED, SyncState.DELIVERED_NOT_EXECUTED, SyncState.NOT_DELIVERED):
                # Already resolved
                continue

            entry = drone_sync_log.get(sid)
            if entry is None:
                rec.state = SyncState.NOT_DELIVERED
                rec.notes = "reconciled: drone has no record"
                summary["not_delivered"].append(sid)
            elif entry.get("executed", False):
                rec.state = SyncState.EXECUTED
                rec.acked_at = entry.get("acked_at", time.time())
                summary["delivered_and_executed"].append(sid)
            else:
                rec.state = SyncState.DELIVERED_NOT_EXECUTED
                rec.acked_at = entry.get("acked_at", time.time())
                summary["delivered_not_executed"].append(sid)

        return summary

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    def pending(self) -> List[SyncRecord]:
        return [r for r in self._records.values() if r.state == SyncState.PENDING]

    def get(self, sync_id: str) -> Optional[SyncRecord]:
        return self._records.get(sync_id)

    def stats(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for r in self._records.values():
            counts[r.state.value] = counts.get(r.state.value, 0) + 1
        return counts

    # ------------------------------------------------------------------
    def _prune(self) -> None:
        if len(self._records) <= self._max_records:
            return
        # Keep only the most recent N
        ordered = sorted(self._records.values(), key=lambda r: r.sent_at)
        to_drop = len(self._records) - self._max_records
        for r in ordered[:to_drop]:
            self._records.pop(r.sync_id, None)


class DroneSyncLog:
    """
    Drone side: an append-only record of every sync_id the drone has
    executed (or received but not executed).
    """
    def __init__(self):
        self._entries: Dict[str, Dict] = {}

    def record(self, sync_id: str, executed: bool):
        self._entries[sync_id] = {
            "executed": executed,
            "acked_at": time.time(),
        }

    def since(self, timestamp: float) -> Dict[str, Dict]:
        return {
            sid: entry for sid, entry in self._entries.items()
            if entry["acked_at"] >= timestamp
        }

    def all(self) -> Dict[str, Dict]:
        return dict(self._entries)

    def __len__(self) -> int:
        return len(self._entries)

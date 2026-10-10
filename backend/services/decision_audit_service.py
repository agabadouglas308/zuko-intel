"""
DecisionAuditService — the lifecycle owner of decision chains.

A decision chain is a set of DecisionRecord rows sharing one decision_id.
Reading them in sequence reconstructs the full reasoning that led to an
action:

    perception -> assessment -> policy -> plan -> pcs -> approval
    -> execution -> outcome

This service:
  - Creates new chains
  - Appends nodes with auto-incrementing sequence numbers
  - Closes chains with a terminal outcome node
  - Provides queries for the API layer

It is pure: no HTTP, no ML, no knowledge of missions or events beyond
their IDs. Callers (reactive proposer, MCE, approval routes) attach
correlation IDs.
"""

import logging
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.models import DecisionRecord

logger = logging.getLogger("decision.audit")


# ---------------------------------------------------------------------------
# Node types and actors
# ---------------------------------------------------------------------------

NODE_PERCEPTION = "perception"
NODE_ASSESSMENT = "assessment"
NODE_POLICY = "policy"
NODE_PLAN = "plan"
NODE_PCS = "pcs"
NODE_APPROVAL = "approval"
NODE_EXECUTION = "execution"
NODE_EFFECTOR = "effector"
NODE_OUTCOME = "outcome"

VALID_NODE_TYPES = {
    NODE_PERCEPTION,
    NODE_ASSESSMENT,
    NODE_POLICY,
    NODE_PLAN,
    NODE_PCS,
    NODE_APPROVAL,
    NODE_EXECUTION,
    NODE_EFFECTOR,
    NODE_OUTCOME,
}


class DecisionAuditError(Exception):
    pass


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------

class DecisionAuditService:
    def __init__(self):
        pass

    # ------------------------------------------------------------------
    # Chain lifecycle
    # ------------------------------------------------------------------
    def start_chain(
        self,
        db: Session,
        node_type: str,
        summary: str,
        payload: Optional[Dict[str, Any]] = None,
        actor: Optional[str] = None,
        mission_id: Optional[str] = None,
        perception_event_id: Optional[str] = None,
        decision_id: Optional[str] = None,
    ) -> DecisionRecord:
        """Create a new chain and return its first node."""
        if node_type not in VALID_NODE_TYPES:
            raise DecisionAuditError(
                f"Invalid node_type '{node_type}'. "
                f"Must be one of: {sorted(VALID_NODE_TYPES)}"
            )

        did = decision_id or str(uuid.uuid4())

        node = DecisionRecord(
            decision_id=did,
            sequence=0,
            mission_id=mission_id,
            perception_event_id=perception_event_id,
            node_type=node_type,
            actor=actor or "system",
            summary=summary,
            payload=payload or {},
        )
        db.add(node)
        db.commit()
        db.refresh(node)
        logger.info("Decision chain %s started with node %s", did, node_type)
        return node

    def append_node(
        self,
        db: Session,
        decision_id: str,
        node_type: str,
        summary: str,
        payload: Optional[Dict[str, Any]] = None,
        actor: Optional[str] = None,
        mission_id: Optional[str] = None,
        perception_event_id: Optional[str] = None,
    ) -> DecisionRecord:
        """Append a node to an existing chain. Sequence is auto-incremented."""
        if node_type not in VALID_NODE_TYPES:
            raise DecisionAuditError(
                f"Invalid node_type '{node_type}'. "
                f"Must be one of: {sorted(VALID_NODE_TYPES)}"
            )

        # Determine next sequence
        latest = (
            db.query(DecisionRecord)
            .filter(DecisionRecord.decision_id == decision_id)
            .order_by(DecisionRecord.sequence.desc())
            .first()
        )
        if latest is None:
            raise DecisionAuditError(f"Chain {decision_id} not found")

        node = DecisionRecord(
            decision_id=decision_id,
            sequence=latest.sequence + 1,
            mission_id=mission_id or latest.mission_id,
            perception_event_id=perception_event_id or latest.perception_event_id,
            node_type=node_type,
            actor=actor or "system",
            summary=summary,
            payload=payload or {},
        )
        db.add(node)
        db.commit()
        db.refresh(node)
        return node

    def close_chain(
        self,
        db: Session,
        decision_id: str,
        summary: str,
        payload: Optional[Dict[str, Any]] = None,
        actor: Optional[str] = None,
    ) -> DecisionRecord:
        """Close a chain with an outcome node."""
        return self.append_node(
            db=db,
            decision_id=decision_id,
            node_type=NODE_OUTCOME,
            summary=summary,
            payload=payload,
            actor=actor or "system",
        )

    # ------------------------------------------------------------------
    # Effector recording
    # ------------------------------------------------------------------
    def append_effector_node(
        self,
        db: Session,
        decision_id: str,
        effector_id: str,
        effector_category: str,
        effector_lethality: str,
        authorization_tier: int,
        target: Optional[Dict[str, Any]] = None,
        authorized_by: Optional[str] = None,
        authorization_ts: Optional[str] = None,
        actor: Optional[str] = None,
    ) -> DecisionRecord:
        """
        Record a specific effector being fired.

        - effector_id:       e.g. "rf_jam", "net_capture", "kinetic_intercept"
        - effector_category: electronic | directed_energy | cyber | physical | kinetic
        - effector_lethality: reversible | non_lethal | lethal_to_equipment | lethal
        - authorization_tier: 0-7 from the reaction policy ladder
        - authorized_by:     human identity (required for kinetic)
        """
        summary = f"Effector fired: {effector_id} ({effector_category})"
        if authorized_by:
            summary += f" — authorized by {authorized_by}"

        return self.append_node(
            db=db,
            decision_id=decision_id,
            node_type=NODE_EFFECTOR,
            summary=summary,
            payload={
                "effector_id": effector_id,
                "category": effector_category,
                "lethality": effector_lethality,
                "authorization_tier": authorization_tier,
                "target": target or {},
                "authorized_by": authorized_by,
                "authorization_ts": authorization_ts,
            },
            actor=actor or authorized_by or "system",
        )

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    def get_chain(self, db: Session, decision_id: str) -> List[DecisionRecord]:
        """Return all nodes of a chain, ordered by sequence."""
        return (
            db.query(DecisionRecord)
            .filter(DecisionRecord.decision_id == decision_id)
            .order_by(DecisionRecord.sequence.asc())
            .all()
        )

    def list_chains(
        self,
        db: Session,
        mission_id: Optional[str] = None,
        perception_event_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """
        List unique decision chains (grouped by decision_id), with
        optional filters. Returns a paginated result.
        """
        # Find unique decision_ids matching the filters
        q = db.query(DecisionRecord.decision_id).distinct()
        if mission_id:
            q = q.filter(DecisionRecord.mission_id == mission_id)
        if perception_event_id:
            q = q.filter(DecisionRecord.perception_event_id == perception_event_id)

        total = q.count()
        rows = q.order_by(DecisionRecord.decision_id).offset(offset).limit(limit).all()
        chain_ids = [r[0] for r in rows]

        chains = []
        for did in chain_ids:
            nodes = self.get_chain(db, did)
            if not nodes:
                continue
            first = nodes[0]
            last = nodes[-1]
            chains.append({
                "decision_id": did,
                "mission_id": first.mission_id,
                "perception_event_id": first.perception_event_id,
                "first_node_at": first.timestamp.isoformat() if first.timestamp else None,
                "last_node_at": last.timestamp.isoformat() if last.timestamp else None,
                "node_count": len(nodes),
                "final_outcome": last.summary if last.node_type == NODE_OUTCOME else None,
            })

        return {
            "items": chains,
            "pagination": {
                "total": total,
                "limit": limit,
                "offset": offset,
                "has_more": offset + limit < total,
            },
        }

    def is_closed(self, db: Session, decision_id: str) -> bool:
        """A chain is closed if its last node is an outcome."""
        nodes = self.get_chain(db, decision_id)
        if not nodes:
            return False
        return nodes[-1].node_type == NODE_OUTCOME

    # ------------------------------------------------------------------
    # Serialisation
    # ------------------------------------------------------------------
    @staticmethod
    def to_dict(node: DecisionRecord) -> Dict[str, Any]:
        return {
            "id": node.id,
            "decision_id": node.decision_id,
            "sequence": node.sequence,
            "mission_id": node.mission_id,
            "perception_event_id": node.perception_event_id,
            "node_type": node.node_type,
            "timestamp": node.timestamp.isoformat() if node.timestamp else None,
            "actor": node.actor,
            "summary": node.summary,
            "payload": node.payload,
        }

    @staticmethod
    def chain_to_dict(nodes: List[DecisionRecord]) -> Dict[str, Any]:
        if not nodes:
            return {"decision_id": None, "nodes": []}
        return {
            "decision_id": nodes[0].decision_id,
            "mission_id": nodes[0].mission_id,
            "perception_event_id": nodes[0].perception_event_id,
            "node_count": len(nodes),
            "closed": nodes[-1].node_type == NODE_OUTCOME,
            "nodes": [DecisionAuditService.to_dict(n) for n in nodes],
        }


decision_audit_service = DecisionAuditService()

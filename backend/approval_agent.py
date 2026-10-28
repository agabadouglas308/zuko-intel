import asyncio
import uuid
from typing import Dict, Any, Optional
from datetime import datetime
from sqlalchemy.orm import Session

from sqlalchemy.exc import IntegrityError

from backend.models import (
    ApprovalRequest, ApprovalSignature, ApprovalStatus,
    Tool, ToolPermission, User,
)
from backend.database import SessionLocal
from src.util.time import utcnow

# Roles that may sign a request when the request did not declare any.
DEFAULT_SIGNER_ROLES = ("admin", "approver")

class ApprovalService:
    """
    Handles approval requests using the database and JWT authentication.
    Integrates with existing FastAPI routes.
    """
    def __init__(self, db: Session, current_user: User):
        self.db = db
        self.current_user = current_user

    def create_request(
        self,
        action_type: str,
        action_details: Dict[str, Any],
        required_signatures: int = 1,
        required_roles: Optional[list] = None,
    ) -> str:
        """Create a new approval request in the database."""
        request_id = str(uuid.uuid4())
        approval = ApprovalRequest(
            request_id=request_id,
            requester_id=self.current_user.id,
            action_type=action_type,
            action_details=action_details,
            status=ApprovalStatus.PENDING,
            required_signatures=max(1, int(required_signatures)),
            required_roles=list(required_roles) if required_roles else None,
        )
        self.db.add(approval)
        self.db.commit()
        self.db.refresh(approval)
        return request_id

    def get_status(self, request_id: str) -> Dict[str, Any]:
        """Get the current status of a request."""
        approval = self.db.query(ApprovalRequest).filter(
            ApprovalRequest.request_id == request_id
        ).first()
        if not approval:
            raise ValueError(f"Request {request_id} not found")
        return {
            "request_id": approval.request_id,
            "status": approval.status.value,
            "requester_id": approval.requester_id,
            "approver_id": approval.approver_id,
            "created_at": approval.created_at,
            "resolved_at": approval.resolved_at,
            "reason": approval.reason,
            "action_details": approval.action_details,
        }

    # ------------------------------------------------------------------
    # Multi-signature core
    # ------------------------------------------------------------------
    def _required_roles(self, approval: ApprovalRequest) -> list:
        if approval.required_roles:
            return list(approval.required_roles)
        details = approval.action_details or {}
        return list(details.get("approver_roles") or DEFAULT_SIGNER_ROLES)

    def _allows_self_signature(self, approval: ApprovalRequest) -> bool:
        """The requester may sign tiers 0-4; tiers 5-6 need a distinct person."""
        details = approval.action_details or {}
        tier = details.get("tier")
        if tier is None:
            return False
        try:
            return int(tier) <= 4
        except (TypeError, ValueError):
            return False

    def signatures(self, request_id: str) -> list:
        return (
            self.db.query(ApprovalSignature)
            .filter(ApprovalSignature.request_id == request_id)
            .order_by(ApprovalSignature.created_at.asc())
            .all()
        )

    def sign(self, request_id: str, decision: str, comment: Optional[str] = None) -> ApprovalRequest:
        """Record one person's decision and resolve the request if complete.

        Raises:
            ValueError: unknown request, not pending, duplicate signature.
            PermissionError: role not permitted, or self-signing forbidden.
        """
        if decision not in ("approve", "deny"):
            raise ValueError("decision must be 'approve' or 'deny'")

        approval = self.db.query(ApprovalRequest).filter(
            ApprovalRequest.request_id == request_id,
            ApprovalRequest.status == ApprovalStatus.PENDING,
        ).first()
        if not approval:
            raise ValueError("Request is not pending")

        required_roles = self._required_roles(approval)
        if self.current_user.role not in required_roles:
            raise PermissionError(
                f"Role '{self.current_user.role}' cannot sign; required: {required_roles}"
            )

        is_requester = approval.requester_id == self.current_user.id
        if is_requester and not self._allows_self_signature(approval):
            from backend.config import settings
            tier = (approval.action_details or {}).get("tier")
            # Local-development escape hatch, preserved from the mission
            # route: an admin may self-approve a legacy (non-tiered) request.
            dev_escape = (
                tier is None
                and settings.DEBUG
                and self.current_user.role == "admin"
            )
            if not dev_escape:
                raise PermissionError(
                    "The requester cannot sign this request"
                    + (" (tier 5-6 requires a distinct signer)" if tier else "")
                )

        signature = ApprovalSignature(
            request_id=request_id,
            user_id=self.current_user.id,
            role=self.current_user.role,
            decision=decision,
            comment=comment,
        )
        self.db.add(signature)

        try:
            self.db.flush()
        except IntegrityError:
            self.db.rollback()
            raise ValueError("You have already signed this request")

        if decision == "deny":
            approval.status = ApprovalStatus.DENIED
            approval.approver_id = self.current_user.id
            approval.resolved_at = utcnow()
            approval.reason = comment or "Denied"
        else:
            approvals = (
                self.db.query(ApprovalSignature)
                .filter(
                    ApprovalSignature.request_id == request_id,
                    ApprovalSignature.decision == "approve",
                )
                .count()
            )
            if approvals >= int(approval.required_signatures or 1):
                approval.status = ApprovalStatus.APPROVED
                approval.approver_id = self.current_user.id
                approval.resolved_at = utcnow()
            if comment:
                approval.reason = comment

        self.db.commit()
        self.db.refresh(approval)
        return approval

    def signature_progress(self, approval: ApprovalRequest) -> Dict[str, Any]:
        approvals = [
            s for s in self.signatures(approval.request_id) if s.decision == "approve"
        ]
        return {
            "required_signatures": int(approval.required_signatures or 1),
            "signatures_collected": len(approvals),
            "required_roles": self._required_roles(approval),
            "signers": [s.user_id for s in approvals],
        }

    def approve(self, request_id: str, reason: str = None) -> bool:
        """Approve a pending request (single signature unless configured)."""
        try:
            self.sign(request_id, "approve", reason)
            return True
        except (ValueError, PermissionError):
            return False

    def deny(self, request_id: str, reason: str) -> bool:
        """Deny a pending request. A deny is an immediate veto."""
        try:
            self.sign(request_id, "deny", reason)
            return True
        except (ValueError, PermissionError):
            return False

    async def wait_for_approval_async(self, request_id: str, poll_interval: float = 0.5, timeout: float = 60.0) -> Dict[str, Any]:
        """
        Async polling for approval status. Does NOT block the event loop.
        """
        start_time = utcnow()
        while True:
            status = self.get_status(request_id)
            if status["status"] != "pending":
                return status
            elapsed = (utcnow() - start_time).total_seconds()
            if elapsed > timeout:
                raise TimeoutError(f"Approval request {request_id} timed out")
            await asyncio.sleep(poll_interval)

    def wait_for_approval_sync(self, request_id: str, poll_interval: float = 0.5, timeout: float = 60.0) -> Dict[str, Any]:
        """Synchronous polling for CLI/background tasks."""
        import time
        start_time = time.time()
        while True:
            status = self.get_status(request_id)
            if status["status"] != "pending":
                return status
            if (time.time() - start_time) > timeout:
                raise TimeoutError(f"Approval request {request_id} timed out")
            time.sleep(poll_interval)

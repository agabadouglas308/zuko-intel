import asyncio
import uuid
from typing import Dict, Any, Optional
from datetime import datetime
from sqlalchemy.orm import Session

from backend.models import ApprovalRequest, ApprovalStatus, Tool, ToolPermission, User
from backend.database import SessionLocal

class ApprovalService:
    """
    Handles approval requests using the database and JWT authentication.
    Integrates with existing FastAPI routes.
    """
    def __init__(self, db: Session, current_user: User):
        self.db = db
        self.current_user = current_user

    def create_request(self, action_type: str, action_details: Dict[str, Any]) -> str:
        """Create a new approval request in the database."""
        request_id = str(uuid.uuid4())
        approval = ApprovalRequest(
            request_id=request_id,
            requester_id=self.current_user.id,
            action_type=action_type,
            action_details=action_details,
            status=ApprovalStatus.PENDING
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

    def approve(self, request_id: str, reason: str = None) -> bool:
        """Approve a pending request."""
        approval = self.db.query(ApprovalRequest).filter(
            ApprovalRequest.request_id == request_id,
            ApprovalRequest.status == ApprovalStatus.PENDING
        ).first()
        if not approval:
            return False
        approval.status = ApprovalStatus.APPROVED
        approval.approver_id = self.current_user.id
        approval.resolved_at = datetime.utcnow()
        approval.reason = reason
        self.db.commit()
        return True

    def deny(self, request_id: str, reason: str) -> bool:
        """Deny a pending request."""
        approval = self.db.query(ApprovalRequest).filter(
            ApprovalRequest.request_id == request_id,
            ApprovalRequest.status == ApprovalStatus.PENDING
        ).first()
        if not approval:
            return False
        approval.status = ApprovalStatus.DENIED
        approval.approver_id = self.current_user.id
        approval.resolved_at = datetime.utcnow()
        approval.reason = reason
        self.db.commit()
        return True

    async def wait_for_approval_async(self, request_id: str, poll_interval: float = 0.5, timeout: float = 60.0) -> Dict[str, Any]:
        """
        Async polling for approval status. Does NOT block the event loop.
        """
        start_time = datetime.utcnow()
        while True:
            status = self.get_status(request_id)
            if status["status"] != "pending":
                return status
            elapsed = (datetime.utcnow() - start_time).total_seconds()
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

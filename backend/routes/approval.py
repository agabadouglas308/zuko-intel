from pydantic import BaseModel
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from datetime import datetime

from backend.database import get_db
from backend.models import ApprovalRequest, ApprovalStatus, User
from backend.routes.auth import get_current_user
from backend.dependencies import require_role
from backend.approval_agent import ApprovalService
from src.util.time import utcnow

router = APIRouter()


def _approval_for_user(db: Session, request_id: str, user: User):
    approval = db.query(ApprovalRequest).filter(
        ApprovalRequest.request_id == request_id
    ).first()
    if not approval:
        raise HTTPException(status_code=404, detail="Request not found")
    requester = db.query(User).filter(User.id == approval.requester_id).first()
    if not requester or requester.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Request not found")
    return approval

# Schemas
class ApprovalRequestCreate(BaseModel):
    action_type: str
    action_details: dict

class ApprovalRequestOut(BaseModel):
    request_id: str
    requester_id: str
    approver_id: str | None
    action_type: str
    action_details: dict
    status: str
    created_at: datetime
    resolved_at: datetime | None
    reason: str | None

class ApprovalAction(BaseModel):
    reason: str | None = None

class SignRequest(BaseModel):
    decision: str          # "approve" | "deny"
    comment: str | None = None

@router.post("/approval/request", response_model=ApprovalRequestOut)
def create_approval_request(
    request_data: ApprovalRequestCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new approval request."""
    approval = ApprovalRequest(
        request_id=str(uuid.uuid4()),
        requester_id=current_user.id,
        action_type=request_data.action_type,
        action_details=request_data.action_details,
        status=ApprovalStatus.PENDING
    )
    db.add(approval)
    db.commit()
    db.refresh(approval)
    return ApprovalRequestOut(
        request_id=approval.request_id,
        requester_id=approval.requester_id,
        approver_id=approval.approver_id,
        action_type=approval.action_type,
        action_details=approval.action_details,
        status=approval.status.value,
        created_at=approval.created_at,
        resolved_at=approval.resolved_at,
        reason=approval.reason
    )

@router.get("/approval/pending", response_model=list[ApprovalRequestOut])
def list_pending_requests(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List all pending approval requests (approvers only)."""
    # Only users with role 'admin' or 'approver' can see pending requests
    if current_user.role not in ["admin", "approver"]:
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    requests = (
        db.query(ApprovalRequest)
        .join(User, User.id == ApprovalRequest.requester_id)
        .filter(
            ApprovalRequest.status == ApprovalStatus.PENDING,
            User.tenant_id == current_user.tenant_id,
        ).order_by(ApprovalRequest.created_at.desc()).all()
    )

    return [
        ApprovalRequestOut(
            request_id=r.request_id,
            requester_id=r.requester_id,
            approver_id=r.approver_id,
            action_type=r.action_type,
            action_details=r.action_details,
            status=r.status.value,
            created_at=r.created_at,
            resolved_at=r.resolved_at,
            reason=r.reason
        ) for r in requests
    ]

@router.post("/approval/{request_id}/approve", response_model=ApprovalRequestOut)
def approve_request(
    request_id: str,
    data: ApprovalAction,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Approve a pending request. Multi-signature requests stay pending
    until enough distinct signers have approved."""
    _approval_for_user(db, request_id, current_user)
    service = ApprovalService(db, current_user)
    try:
        approval = service.sign(request_id, "approve", data.reason)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return ApprovalRequestOut(
        request_id=approval.request_id,
        requester_id=approval.requester_id,
        approver_id=approval.approver_id,
        action_type=approval.action_type,
        action_details=approval.action_details,
        status=approval.status.value,
        created_at=approval.created_at,
        resolved_at=approval.resolved_at,
        reason=approval.reason
    )

@router.post("/approval/{request_id}/deny", response_model=ApprovalRequestOut)
def deny_request(
    request_id: str,
    data: ApprovalAction,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Deny a pending request. One deny is an immediate veto."""
    _approval_for_user(db, request_id, current_user)
    service = ApprovalService(db, current_user)
    try:
        approval = service.sign(request_id, "deny", data.reason)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return ApprovalRequestOut(
        request_id=approval.request_id,
        requester_id=approval.requester_id,
        approver_id=approval.approver_id,
        action_type=approval.action_type,
        action_details=approval.action_details,
        status=approval.status.value,
        created_at=approval.created_at,
        resolved_at=approval.resolved_at,
        reason=approval.reason
    )

@router.post("/approval/{request_id}/sign")
def sign_request(
    request_id: str,
    data: SignRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Record a signature and report progress.

    Returns status=pending with signatures_collected<required until the
    threshold is met; a deny resolves the request immediately.
    """
    _approval_for_user(db, request_id, current_user)
    service = ApprovalService(db, current_user)
    try:
        approval = service.sign(request_id, data.decision, data.comment)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    progress = service.signature_progress(approval)
    return {
        "request_id": approval.request_id,
        "status": approval.status.value,
        **progress,
    }

@router.get("/approval/{request_id}", response_model=ApprovalRequestOut)
def get_approval_status(
    request_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get the status of an approval request."""
    approval = _approval_for_user(db, request_id, current_user)
    # Users can only see their own requests, or approvers can see any
    if approval.requester_id != current_user.id and current_user.role not in ["admin", "approver"]:
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    return ApprovalRequestOut(
        request_id=approval.request_id,
        requester_id=approval.requester_id,
        approver_id=approval.approver_id,
        action_type=approval.action_type,
        action_details=approval.action_details,
        status=approval.status.value,
        created_at=approval.created_at,
        resolved_at=approval.resolved_at,
        reason=approval.reason
    )

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from typing import Optional
from datetime import datetime, timedelta

from backend.database import get_db
from backend.models import AuditLog, User
from backend.routes.auth import get_current_user

router = APIRouter()


@router.get("/audit")
async def query_audit_log(
    action: Optional[str] = None,
    mission_id: Optional[str] = None,
    user_id: Optional[str] = None,
    since_minutes: int = Query(60, ge=1, le=10080),  # up to 7 days
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Query the PostgreSQL audit log. Restricted to admin/approver roles.
    """
    if current_user.role not in ("admin", "approver"):
        from fastapi import HTTPException
        raise HTTPException(403, "Only admin/approver can read the audit log")

    q = db.query(AuditLog)
    cutoff = datetime.utcnow() - timedelta(minutes=since_minutes)
    q = q.filter(AuditLog.timestamp >= cutoff)
    if action:
        q = q.filter(AuditLog.action == action)
    if mission_id:
        q = q.filter(AuditLog.mission_id == mission_id)
    if user_id:
        q = q.filter(AuditLog.user_id == user_id)

    rows = q.order_by(AuditLog.timestamp.desc()).limit(limit).all()

    return [
        {
            "timestamp": r.timestamp.isoformat() if r.timestamp else None,
            "action": r.action,
            "mission_id": r.mission_id,
            "user_id": r.user_id,
            "details": r.details,
        }
        for r in rows
    ]

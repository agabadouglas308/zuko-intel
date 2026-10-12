"""
Audit log query API.

- Filters: action, mission_id, user_id, since_minutes
- Pagination: limit, offset
- Response: items + total count + pagination info
- Format: json (default) or csv
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from typing import Optional
from datetime import datetime, timedelta
import csv
import io

from backend.database import get_db
from backend.models import AuditLog, User
from backend.routes.auth import get_current_user
from src.util.time import utcnow

router = APIRouter()


@router.get("/audit")
async def query_audit_log(
    action: Optional[str] = None,
    mission_id: Optional[str] = None,
    user_id: Optional[str] = None,
    since_minutes: int = Query(60, ge=1, le=43200),    # up to 30 days
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    format: str = Query("json", pattern="^(json|csv)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in ("admin", "approver"):
        raise HTTPException(403, "Only admin/approver can read the audit log")

    cutoff = utcnow() - timedelta(minutes=since_minutes)

    q = db.query(AuditLog).filter(AuditLog.timestamp >= cutoff)
    if action:
        q = q.filter(AuditLog.action == action)
    if mission_id:
        q = q.filter(AuditLog.mission_id == mission_id)
    if user_id:
        q = q.filter(AuditLog.user_id == user_id)

    total = q.count()
    rows = q.order_by(AuditLog.timestamp.desc()).offset(offset).limit(limit).all()

    items = [
        {
            "timestamp": r.timestamp.isoformat() if r.timestamp else None,
            "action": r.action,
            "mission_id": r.mission_id,
            "user_id": r.user_id,
            "details": r.details,
        }
        for r in rows
    ]

    if format == "csv":
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=["timestamp", "action", "mission_id", "user_id", "details"])
        writer.writeheader()
        for it in items:
            writer.writerow({**it, "details": str(it["details"])})
        buf.seek(0)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=audit.csv"},
        )

    return {
        "items": items,
        "pagination": {
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + limit < total,
        },
    }

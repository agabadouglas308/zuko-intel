from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.routes.auth import get_current_user
from backend.models import User

def require_role(required_role: str):
    def role_checker(current_user: User = Depends(get_current_user)):
        if current_user.role != required_role and current_user.role != "admin":
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return current_user
    return role_checker

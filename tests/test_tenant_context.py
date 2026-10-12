"""Phase 12.2a — tenant model, context, and default bootstrap."""
import uuid

import pytest

from src.tenancy.context import (
    TenantContext,
    context_from_claims,
    default_context,
    DEFAULT_TENANT_CODE,
    DEFAULT_TENANT_NAME,
)
from backend.services.tenant_service import (
    TenantService,
    TenantServiceError,
    tenant_service,
)


# ---------------------------------------------------------------------------
# Context
# ---------------------------------------------------------------------------

def test_context_from_full_claims():
    ctx = context_from_claims({
        "sub": "alice",
        "role": "operator",
        "tenant_id": "abc-123",
        "tenant": "ug",
    })
    assert ctx.tenant_id == "abc-123"
    assert ctx.tenant_code == "ug"
    assert ctx.is_default is False
    assert ctx.is_anonymous() is False


def test_context_from_missing_claims_falls_back_to_default():
    ctx = context_from_claims({"sub": "alice", "role": "operator"})
    assert ctx.is_default is True
    assert ctx.tenant_code == DEFAULT_TENANT_CODE
    assert ctx.tenant_id is None


def test_context_with_only_code():
    ctx = context_from_claims({"tenant": "ke"})
    assert ctx.tenant_id is None
    assert ctx.tenant_code == "ke"
    assert ctx.is_default is False


def test_context_with_only_id():
    ctx = context_from_claims({"tenant_id": "xyz"})
    assert ctx.tenant_id == "xyz"
    assert ctx.tenant_code is None
    assert ctx.is_default is False


def test_default_context_shape():
    ctx = default_context()
    assert ctx.is_default is True
    assert ctx.tenant_code == DEFAULT_TENANT_CODE
    assert ctx.tenant_id is None


# ---------------------------------------------------------------------------
# TenantService
# ---------------------------------------------------------------------------

def test_ensure_default_is_idempotent():
    from backend.database import SessionLocal
    db = SessionLocal()
    try:
        t1 = tenant_service.ensure_default(db)
        t2 = tenant_service.ensure_default(db)
        assert t1.id == t2.id
        assert t1.code == DEFAULT_TENANT_CODE
        assert t1.display_name == DEFAULT_TENANT_NAME
    finally:
        db.close()


def test_create_custom_tenant():
    from backend.database import SessionLocal
    svc = TenantService()
    db = SessionLocal()
    try:
        code = f"xx_{uuid.uuid4().hex[:6]}"
        t = svc.create(db, code=code, display_name="Test Nation")
        assert t.id
        assert t.code == code
        # Cleanup
        db.delete(t)
        db.commit()
    finally:
        db.close()


def test_create_duplicate_code_raises():
    from backend.database import SessionLocal
    svc = TenantService()
    db = SessionLocal()
    try:
        code = f"xx_{uuid.uuid4().hex[:6]}"
        t = svc.create(db, code=code, display_name="Test")
        try:
            with pytest.raises(TenantServiceError):
                svc.create(db, code=code, display_name="Duplicate")
        finally:
            db.delete(t)
            db.commit()
    finally:
        db.close()


def test_get_by_code_and_id():
    from backend.database import SessionLocal
    db = SessionLocal()
    try:
        t = tenant_service.ensure_default(db)
        assert tenant_service.get_by_code(db, DEFAULT_TENANT_CODE).id == t.id
        assert tenant_service.get_by_id(db, t.id).code == DEFAULT_TENANT_CODE
    finally:
        db.close()


def test_existing_users_backfilled_into_default_tenant():
    """
    Any user with tenant_id=None gets assigned to the default tenant
    on bootstrap. This is what makes single-tenant installs keep
    working when multi-tenancy is introduced.
    """
    from backend.database import SessionLocal
    from backend.models import User
    from backend.routes.auth import get_password_hash

    db = SessionLocal()
    try:
        # Create a user with no tenant
        username = f"orphan_{uuid.uuid4().hex[:6]}"
        u = User(
            id=str(uuid.uuid4()),
            username=username,
            hashed_password=get_password_hash("test"),
            role="operator",
            is_active=1,
            tenant_id=None,
        )
        db.add(u)
        db.commit()

        # Bootstrap assigns them
        default_t = tenant_service.ensure_default(db)
        db.refresh(u)
        assert u.tenant_id == default_t.id

        # Cleanup
        db.delete(u)
        db.commit()
    finally:
        db.close()

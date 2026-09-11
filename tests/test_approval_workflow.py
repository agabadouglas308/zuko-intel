import sys, os, uuid
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Override DB before importing models
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from backend.models import (
    Base, User, ApprovalRequest, ApprovalStatus,
)
from backend.approval_agent import ApprovalService
from backend.routes.auth import get_password_hash


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    yield db
    db.close()


@pytest.fixture
def user(db_session):
    u = User(
        id=str(uuid.uuid4()),
        username="operator1",
        hashed_password=get_password_hash("pass123"),
        role="operator",
        is_active=1,
    )
    db_session.add(u)
    db_session.commit()
    db_session.refresh(u)
    return u


@pytest.fixture
def approver(db_session):
    u = User(
        id=str(uuid.uuid4()),
        username="approver1",
        hashed_password=get_password_hash("pass123"),
        role="approver",
        is_active=1,
    )
    db_session.add(u)
    db_session.commit()
    db_session.refresh(u)
    return u


def test_create_request(db_session, user):
    svc = ApprovalService(db_session, user)
    rid = svc.create_request("tool_execution", {"tool": "greet"})
    assert rid is not None
    status = svc.get_status(rid)
    assert status["status"] == "pending"
    assert status["requester_id"] == user.id
    assert status["action_details"] == {"tool": "greet"}


def test_approve_request(db_session, user, approver):
    svc_user = ApprovalService(db_session, user)
    rid = svc_user.create_request("mission_launch", {"mission_id": "abc"})

    svc_approver = ApprovalService(db_session, approver)
    ok = svc_approver.approve(rid, reason="ok")
    assert ok is True

    status = svc_user.get_status(rid)
    assert status["status"] == "approved"
    assert status["approver_id"] == approver.id
    assert status["reason"] == "ok"


def test_deny_request(db_session, user, approver):
    svc_user = ApprovalService(db_session, user)
    rid = svc_user.create_request("tool_execution", {"tool": "danger"})

    svc_approver = ApprovalService(db_session, approver)
    ok = svc_approver.deny(rid, reason="not allowed")
    assert ok is True

    status = svc_user.get_status(rid)
    assert status["status"] == "denied"
    assert status["reason"] == "not allowed"


def test_cannot_approve_twice(db_session, user, approver):
    svc_user = ApprovalService(db_session, user)
    rid = svc_user.create_request("x", {})

    svc_approver = ApprovalService(db_session, approver)
    assert svc_approver.approve(rid, reason="first") is True
    # Second approval should fail since state is no longer PENDING
    assert svc_approver.approve(rid, reason="second") is False


def test_get_missing_request_raises(db_session, user):
    svc = ApprovalService(db_session, user)
    with pytest.raises(ValueError):
        svc.get_status("nonexistent-id")

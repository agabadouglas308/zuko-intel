"""Phase 12.4 — SSO / OIDC."""
import uuid

import pytest

from src.sso import state_store, SSOStateStore, OIDCService, OIDCError
from backend.services.sso_service import SSOService, SSOServiceError
from backend.models import SSOConfig, Tenant, User


# ---------------------------------------------------------------------------
# State store
# ---------------------------------------------------------------------------

def test_state_store_creates_and_consumes():
    s = SSOStateStore()
    p = s.create("cfg-1")
    assert p.state
    assert p.nonce
    assert p.config_id == "cfg-1"

    got = s.consume(p.state)
    assert got is not None
    assert got.config_id == "cfg-1"

    # Second consume is a no-op (single-use).
    assert s.consume(p.state) is None


def test_state_store_rejects_unknown():
    s = SSOStateStore()
    assert s.consume("not-a-real-state") is None


def test_state_store_expires():
    s = SSOStateStore(ttl_s=0.001)
    p = s.create("cfg")
    import time
    time.sleep(0.005)
    assert s.consume(p.state) is None


# ---------------------------------------------------------------------------
# OIDC service — pure helpers
# ---------------------------------------------------------------------------

def test_authorize_url_contains_required_params():
    svc = OIDCService()
    doc = {"authorization_endpoint": "https://idp.example/authorize"}
    url = svc.build_authorize_url(
        doc=doc,
        client_id="client-1",
        redirect_uri="https://zuko.example/auth/sso/callback",
        state="state-xyz",
        nonce="nonce-xyz",
    )
    for piece in ("response_type=code", "client_id=client-1",
                  "state=state-xyz", "nonce=nonce-xyz", "scope=openid"):
        assert piece in url


def test_authorize_url_handles_existing_query_string():
    svc = OIDCService()
    doc = {"authorization_endpoint": "https://idp.example/authorize?foo=bar"}
    url = svc.build_authorize_url(
        doc=doc, client_id="c", redirect_uri="r", state="s", nonce="n",
    )
    assert url.startswith("https://idp.example/authorize?foo=bar&")


# ---------------------------------------------------------------------------
# SSOService — find_by_domain
# ---------------------------------------------------------------------------

@pytest.fixture
def sso_config(db_session):
    """A synthetic SSO config attached to the test tenant."""
    from backend.services.tenant_service import tenant_service
    t = tenant_service.ensure_default(db_session)
    c = SSOConfig(
        id=str(uuid.uuid4()),
        tenant_id=t.id,
        display_name="Test IdP",
        issuer="https://idp.example/",
        client_id="cid",
        client_secret="csec",
        redirect_uri="https://zuko.example/auth/sso/callback",
        email_domain="mod.gov.ug",
        default_role="operator",
        role_mapping={"Zuko-Admins": "admin"},
        auto_provision=1,
        active=1,
    )
    db_session.add(c)
    db_session.commit()
    db_session.refresh(c)
    yield c
    db_session.delete(c)
    db_session.commit()


def test_find_config_by_domain(sso_config, db_session):
    svc = SSOService()
    match = svc.find_config_by_domain(db_session, "alice@mod.gov.ug")
    assert match is not None
    assert match.id == sso_config.id

    assert svc.find_config_by_domain(db_session, "alice@other.gov") is None
    assert svc.find_config_by_domain(db_session, "no-at-sign") is None


# ---------------------------------------------------------------------------
# Provisioning
# ---------------------------------------------------------------------------

def test_find_or_create_provisions_new_user(sso_config, db_session):
    svc = SSOService()
    claims = {
        "iss": "https://idp.example/",
        "sub": "idp-subject-001",
        "email": "alice@mod.gov.ug",
        "preferred_username": "alice@mod.gov.ug",
        "groups": ["Zuko-Admins"],
    }
    user = svc.find_or_create_user(db_session, sso_config, claims)
    assert user.auth_source == "sso"
    assert user.sso_subject == "idp-subject-001"
    assert user.sso_issuer == "https://idp.example/"
    assert user.tenant_id == sso_config.tenant_id
    assert user.role == "admin"  # from role_mapping


def test_second_login_finds_same_user(sso_config, db_session):
    svc = SSOService()
    claims = {
        "iss": "https://idp.example/",
        "sub": "idp-subject-002",
        "email": "bob@mod.gov.ug",
        "groups": [],
    }
    u1 = svc.find_or_create_user(db_session, sso_config, claims)
    u2 = svc.find_or_create_user(db_session, sso_config, claims)
    assert u1.id == u2.id


def test_auto_provision_disabled_rejects_new_user(sso_config, db_session):
    sso_config.auto_provision = 0
    db_session.commit()
    svc = SSOService()
    claims = {
        "iss": "https://idp.example/",
        "sub": "idp-subject-003",
        "email": "carol@mod.gov.ug",
    }
    with pytest.raises(SSOServiceError):
        svc.find_or_create_user(db_session, sso_config, claims)


def test_missing_sub_claim_raises(sso_config, db_session):
    svc = SSOService()
    with pytest.raises(SSOServiceError):
        svc.find_or_create_user(db_session, sso_config, {"email": "x@y.z"})


def test_role_mapping_highest_privilege_wins(sso_config, db_session):
    sso_config.role_mapping = {
        "Zuko-Approvers": "approver",
        "Zuko-Admins": "admin",
        "Zuko-Operators": "operator",
    }
    db_session.commit()
    svc = SSOService()
    claims = {
        "iss": "https://idp.example/",
        "sub": "idp-subject-004",
        "email": "dave@mod.gov.ug",
        "groups": ["Zuko-Operators", "Zuko-Approvers", "Zuko-Admins"],
    }
    user = svc.find_or_create_user(db_session, sso_config, claims)
    assert user.role == "admin"


def test_role_mapping_none_falls_back_to_default(sso_config, db_session):
    svc = SSOService()
    claims = {
        "iss": "https://idp.example/",
        "sub": "idp-subject-005",
        "email": "eve@mod.gov.ug",
        "groups": ["Some-Unmapped-Group"],
    }
    user = svc.find_or_create_user(db_session, sso_config, claims)
    assert user.role == "operator"  # default_role


# ---------------------------------------------------------------------------
# Admin API
# ---------------------------------------------------------------------------

async def test_admin_sso_list_requires_admin(client, operator_headers):
    r = await client.get("/admin/sso/configs", headers=operator_headers)
    assert r.status_code == 403


async def test_sso_providers_endpoint_public(client):
    r = await client.get("/auth/sso/providers")
    assert r.status_code == 200
    assert "providers" in r.json()


async def test_sso_start_unknown_email(client):
    r = await client.get(
        "/auth/sso/start?email=nobody@example.com",
        follow_redirects=False,
    )
    assert r.status_code == 404

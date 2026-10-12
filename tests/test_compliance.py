"""Phase 11.2 — compliance profiles."""
import os

import pytest

from src.compliance import (
    ClaimResult,
    ComplianceClaim,
    ComplianceProfile,
    ComplianceVerifier,
    ALL_PROFILES,
    SOVEREIGN_BASELINE,
    AUDIT_COMPLETE,
    C2_INTEGRATED,
    get_profile,
)


# ---------------------------------------------------------------------------
# Claim mechanics
# ---------------------------------------------------------------------------

def test_claim_passes_when_verifier_passes():
    c = ComplianceClaim(id="x", description="d", verify=lambda: ClaimResult(True, "ok"))
    r = c.run()
    assert r.passed is True
    assert r.detail == "ok"


def test_claim_fails_when_verifier_fails():
    c = ComplianceClaim(id="x", description="d", verify=lambda: ClaimResult(False, "nope"))
    r = c.run()
    assert r.passed is False
    assert r.detail == "nope"


def test_claim_catches_verifier_exception():
    def boom():
        raise RuntimeError("exploded")
    c = ComplianceClaim(id="x", description="d", verify=boom)
    r = c.run()
    assert r.passed is False
    assert "RuntimeError" in r.detail


def test_claim_rejects_non_result_return():
    c = ComplianceClaim(id="x", description="d", verify=lambda: "not a result")
    r = c.run()
    assert r.passed is False
    assert "expected ClaimResult" in r.detail


def test_claim_to_dict():
    c = ComplianceClaim(id="x", description="d", category="auth",
                        verify=lambda: ClaimResult(True))
    d = c.to_dict()
    assert d["id"] == "x"
    assert d["category"] == "auth"
    assert "verifier" in d


# ---------------------------------------------------------------------------
# Profile mechanics
# ---------------------------------------------------------------------------

def test_profile_to_dict():
    p = ComplianceProfile(
        id="p1", name="Test", description="desc",
        claims=[ComplianceClaim(id="c1", description="d1", verify=lambda: ClaimResult(True))],
    )
    d = p.to_dict()
    assert d["id"] == "p1"
    assert d["claim_count"] == 1
    assert d["claims"][0]["id"] == "c1"


# ---------------------------------------------------------------------------
# Built-in profiles
# ---------------------------------------------------------------------------

def test_profiles_present():
    ids = {p.id for p in ALL_PROFILES}
    assert "zuko_sovereign_baseline" in ids
    assert "zuko_audit_complete" in ids
    assert "zuko_c2_integrated" in ids


def test_sovereign_baseline_has_expected_claim_ids():
    ids = {c.id for c in SOVEREIGN_BASELINE.claims}
    assert "jwt_secret" in ids
    assert "password_hashing" in ids
    assert "ws_tickets" in ids
    assert "db_local" in ids
    assert "cors_locked" in ids
    assert "audit_log" in ids


def test_audit_complete_has_expected_claim_ids():
    ids = {c.id for c in AUDIT_COMPLETE.claims}
    assert "decision_records" in ids
    assert "policy_versions" in ids
    assert "fleet_events" in ids
    assert "tracks" in ids


def test_get_profile_unknown_raises():
    with pytest.raises(KeyError):
        get_profile("does-not-exist")


# ---------------------------------------------------------------------------
# Verifier
# ---------------------------------------------------------------------------

def test_verifier_verify_profile_shape():
    v = ComplianceVerifier()
    r = v.verify_profile("zuko_sovereign_baseline")
    assert r["profile_id"] == "zuko_sovereign_baseline"
    assert r["total"] >= 1
    assert r["passed"] + r["failed"] == r["total"]
    assert "claims" in r
    for c in r["claims"]:
        assert "id" in c and "passed" in c and "detail" in c


def test_verifier_verify_all_shape():
    v = ComplianceVerifier()
    r = v.verify_all()
    assert "summary" in r
    assert "profiles" in r
    s = r["summary"]
    assert s["profiles"] == len(ALL_PROFILES)
    assert s["total_claims"] == sum(p["total"] for p in r["profiles"])


def test_verifier_unknown_profile_raises():
    v = ComplianceVerifier()
    with pytest.raises(KeyError):
        v.verify_profile("nope")


def test_compliance_detects_default_secret(monkeypatch):
    """The sovereign_baseline jwt_secret claim must catch the dev default."""
    monkeypatch.setenv("SECRET_KEY", "dev-secret-key-change-me")
    v = ComplianceVerifier()
    r = v.verify_profile("zuko_sovereign_baseline")
    claim = next(c for c in r["claims"] if c["id"] == "jwt_secret")
    assert claim["passed"] is False


def test_compliance_accepts_strong_secret(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "a" * 64)
    v = ComplianceVerifier()
    r = v.verify_profile("zuko_sovereign_baseline")
    claim = next(c for c in r["claims"] if c["id"] == "jwt_secret")
    assert claim["passed"] is True


def test_compliance_detects_wildcard_cors(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "*")
    v = ComplianceVerifier()
    r = v.verify_profile("zuko_sovereign_baseline")
    claim = next(c for c in r["claims"] if c["id"] == "cors_locked")
    assert claim["passed"] is False


def test_compliance_detects_cloud_db(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x:y@db.rds.amazonaws.com:5432/z")
    v = ComplianceVerifier()
    r = v.verify_profile("zuko_sovereign_baseline")
    claim = next(c for c in r["claims"] if c["id"] == "db_local")
    assert claim["passed"] is False


def test_c2_profile_passes_when_configured(monkeypatch):
    monkeypatch.setenv("C2_MODE", "file")
    monkeypatch.setenv("C2_FILE_PATH", "logs/c2_events.jsonl")
    v = ComplianceVerifier()
    r = v.verify_profile("zuko_c2_integrated")
    assert r["compliant"] is True

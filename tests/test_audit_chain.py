"""Tests for tamper-evident audit hash chain."""
import json
import tempfile
import os
import pytest

from src.governance.audit_logger import AuditLogger, ZERO_HASH
import src.governance.audit_logger as logger_mod

@pytest.fixture
def temp_log(monkeypatch, tmp_path):
    log_file = tmp_path / "audit.jsonl"
    monkeypatch.setattr(logger_mod, "LOG_FILE", str(log_file))
    monkeypatch.setattr(logger_mod, "_last_hash_cache", None)
    return log_file

def test_chain_links_correctly(temp_log):
    AuditLogger.log("TEST_1", {"msg": "first"})
    AuditLogger.log("TEST_2", {"msg": "second"})
    AuditLogger.log("TEST_3", {"msg": "third"})

    lines = temp_log.read_text().strip().split("\n")
    assert len(lines) == 3

    e1 = json.loads(lines[0])
    e2 = json.loads(lines[1])
    e3 = json.loads(lines[2])

    assert e1["prev_hash"] == ZERO_HASH
    assert e2["prev_hash"] == e1["entry_hash"]
    assert e3["prev_hash"] == e2["entry_hash"]

def test_tampering_breaks_chain(temp_log):
    AuditLogger.log("TEST_1", {"msg": "first"})
    AuditLogger.log("TEST_2", {"msg": "second"})

    # Tamper with the first entry
    lines = temp_log.read_text().strip().split("\n")
    e1 = json.loads(lines[0])
    e1["details"]["msg"] = "HACKED"
    lines[0] = json.dumps(e1)
    temp_log.write_text("\n".join(lines) + "\n")

    # Reload verifier
    import importlib
    import scripts.verify_audit_chain as verifier
    importlib.reload(verifier)
    verifier.LOG_FILE = temp_log

    assert verifier.verify() == 1

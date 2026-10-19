"""
Tamper-evident audit logger.

Each entry is chained to the previous entry using SHA-256.
Format:
    { ...data..., "prev_hash": "...", "entry_hash": "..." }

If a historical entry is modified, every subsequent entry's entry_hash
becomes invalid. Use scripts/verify_audit_chain.py to validate.
"""

import json
import datetime
import os
import hashlib
import threading
from src.util.time import utcnow

LOG_FILE = "logs/audit.jsonl"
ZERO_HASH = "0" * 64

# Ensure thread safety when appending
_lock = threading.Lock()
_last_hash_cache = None

class AuditLogger:
    @classmethod
    def _get_last_hash(cls) -> str:
        global _last_hash_cache
        if _last_hash_cache is not None:
            return _last_hash_cache

        if not os.path.exists(LOG_FILE):
            _last_hash_cache = ZERO_HASH
            return ZERO_HASH

        try:
            with open(LOG_FILE, 'rb') as f:
                # Seek to the end, handling empty files
                f.seek(0, os.SEEK_END)
                if f.tell() == 0:
                    _last_hash_cache = ZERO_HASH
                    return ZERO_HASH

                # Walk backwards to find the last newline
                f.seek(-2, os.SEEK_END)
                while f.tell() > 0 and f.read(1) != b'\n':
                    f.seek(-2, os.SEEK_CUR)

                # Read the last line
                last_line = f.readline().decode('utf-8')
                if not last_line.strip():
                    # File ends with newline, read the line before it
                    f.seek(-2, os.SEEK_END)
                    while f.tell() > 0 and f.read(1) != b'\n':
                        f.seek(-2, os.SEEK_CUR)
                    last_line = f.readline().decode('utf-8')

                entry = json.loads(last_line)
                _last_hash_cache = entry.get("entry_hash", ZERO_HASH)
                return _last_hash_cache
        except Exception:
            _last_hash_cache = ZERO_HASH
            return ZERO_HASH

    @classmethod
    def log(cls, action: str, details: dict, user_id: str = None, mission_id: str = None):
        global _last_hash_cache

        entry = {
            "timestamp": utcnow().isoformat() + "Z",
            "action": action,
            "details": details,
        }
        if user_id:
            entry["user_id"] = user_id
        if mission_id:
            entry["mission_id"] = mission_id

        with _lock:
            prev_hash = cls._get_last_hash()

            # Canonicalize the entry for hashing (stable sort keys)
            canonical = json.dumps(entry, sort_keys=True, separators=(",", ":"))

            # Calculate hash
            payload = prev_hash + canonical
            entry_hash = hashlib.sha256(payload.encode('utf-8')).hexdigest()

            entry["prev_hash"] = prev_hash
            entry["entry_hash"] = entry_hash

            os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
            with open(LOG_FILE, 'a') as f:
                f.write(json.dumps(entry) + "\n")

            _last_hash_cache = entry_hash

        print(f"[AUDIT] {action} logged. (hash: {entry_hash[:8]})")


class Authorizer:
    @staticmethod
    def require_approval(mission):
        print(f"[GOV] Mission {mission.mission_id} requires operator approval.")
        print(f"      Details: {mission.to_dict()}")
        resp = input("[GOV] Approve mission? (Y/N): ").strip().upper()
        if resp == 'Y':
            AuditLogger.log("MISSION_APPROVED", {"mission_id": mission.mission_id})
            return True
        else:
            AuditLogger.log("MISSION_REJECTED", {"mission_id": mission.mission_id})
            return False

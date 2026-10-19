#!/usr/bin/env python3
"""
Verify the integrity of the ZukoIntel audit chain.

Scans logs/audit.jsonl, recomputes the hash of every entry, and
compares it to the stored entry_hash. Reports the exact line number
of any tampering.
"""
import json
import hashlib
import sys
from pathlib import Path

LOG_FILE = Path("logs/audit.jsonl")

def verify():
    if not LOG_FILE.exists():
        print(f"[ok] No audit log found at {LOG_FILE}.")
        return 0

    prev_hash = "0" * 64
    line_no = 0
    errors = 0
    legacy_count = 0
    verified_any = False

    with LOG_FILE.open("r", encoding="utf-8") as f:
        for line in f:
            line_no += 1
            line = line.strip()
            if not line:
                continue

            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                print(f"[fail] Line {line_no}: Invalid JSON")
                errors += 1
                continue

            # 1. Verify prev_hash links correctly
            stored_prev = entry.pop("prev_hash", None)
            stored_hash = entry.pop("entry_hash", None)

            if stored_prev is None or stored_hash is None:
                if prev_hash == ZERO_HASH and not verified_any:
                    # We haven't hit the chain yet. This is a legacy entry.
                    legacy_count += 1
                    continue
                else:
                    print(f"[fail] Line {line_no}: Missing hash fields")
                    errors += 1
                    continue

            verified_any = True

            if stored_prev != prev_hash:
                print(f"[fail] Line {line_no}: Broken chain. Expected prev_hash {prev_hash[:8]}, got {stored_prev[:8]}")
                errors += 1

            # 2. Recompute hash
            canonical = json.dumps(entry, sort_keys=True, separators=(",", ":"))
            payload = stored_prev + canonical
            expected_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()

            if stored_hash != expected_hash:
                print(f"[fail] Line {line_no}: Hash mismatch. Expected {expected_hash[:8]}, got {stored_hash[:8]}")
                errors += 1

            prev_hash = stored_hash

    if errors == 0:
        if legacy_count > 0:
            print(f"[ok] Audit chain verified: {line_no - legacy_count} hashed entries intact.")
            print(f"     Skipped {legacy_count} legacy entries (written before hash chain).")
        else:
            print(f"[ok] Audit chain verified: {line_no} entries intact.")
        return 0
    else:
        print(f"[fail] Verification failed with {errors} error(s).")
        return 1

if __name__ == "__main__":
    sys.exit(verify())

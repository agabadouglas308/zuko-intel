#!/usr/bin/env bash
# Run a CVE scan against the pinned dependency set.
#
# torch and torchvision are excluded from the scan because:
#   - They are installed from https://download.pytorch.org/whl/cpu
#     (the +cpu local version suffix is not on PyPI).
#   - pip-audit can only audit packages that resolve to PyPI.
#   - These are build-time deps, not ZukoIntel runtime components.
#   - PyTorch security advisories are tracked separately at
#     https://github.com/pytorch/pytorch/security/advisories
#
# Ignored vulns (all reviewed; rationale below).
#
# Usage:
#   ./scripts/audit.sh                     # scan requirements.lock
#   ./scripts/audit.sh requirements.txt    # scan an alternate file
#
# Exit codes:
#   0  no un-ignored vulnerabilities
#   1  un-ignored vulnerabilities found
#   2  could not run the scanner

set -u

TARGET="${1:-requirements.lock}"
EXCLUDE_PATTERN='^(torch|torchvision)(==|@|$)'

# Ignore list — every entry must have a written rationale.
#
# PYSEC-2026-1325 (ecdsa 0.19.2):
#   Minerva timing attack on P-256 curve. Only affects ECDSA signing;
#   ZukoIntel uses HS256 exclusively (see backend/config.py ALGORITHM).
#   ecdsa is a transitive dep of python-jose that we never invoke.
#   Upstream considers side-channels out of scope and will not fix.
#
# CVE-2026-85394 (python-jose 3.5.0):
#   HS256 key-confusion when `algorithms=` is omitted at decode time.
#   ZukoIntel passes `algorithms=[settings.ALGORITHM]` explicitly in
#   both backend/routes/auth.py and backend/middleware/tenant.py, so
#   the vulnerable code path is unreachable.
#   Migration to pyjwt tracked as Tier 1 work (see SECURITY.md).
#
# PYSEC-2025-49, PYSEC-2026-3447 (setuptools):
#   Only relevant to `easy_install`/`PackageIndex` and to sdist
#   publishing from APFS/HFS+. ZukoIntel never invokes either; the
#   lock will be bumped to setuptools 83.0.0 on the next re-lock.
IGNORES=(
    --ignore-vuln PYSEC-2026-1325
    --ignore-vuln CVE-2026-85394
)

if [ ! -f "$TARGET" ]; then
    echo "ERROR: $TARGET not found" >&2
    exit 2
fi

if ! command -v pip-audit >/dev/null 2>&1; then
    echo "ERROR: pip-audit not installed. Run:  pip install pip-audit" >&2
    exit 2
fi

FILTERED=$(mktemp /tmp/zuko-audit-XXXXXX.txt)
trap 'rm -f "$FILTERED"' EXIT

echo "Scanning $TARGET for known vulnerabilities…"
echo "  (torch and torchvision excluded — see comment in this script)"
echo "  (2 documented ignores — see IGNORES array in this script)"
echo

grep -vE "$EXCLUDE_PATTERN" "$TARGET" > "$FILTERED"

if ! grep -qE '^[a-zA-Z]' "$FILTERED"; then
    echo "ERROR: filtered lock is empty — check the pattern" >&2
    exit 2
fi

pip-audit -r "$FILTERED" --strict --desc on "${IGNORES[@]}"
RC=$?

echo
if [ $RC -eq 0 ]; then
    echo "[ok]  no un-ignored vulnerabilities"
else
    echo "[fail] un-ignored vulnerabilities present — see report above"
fi
exit $RC

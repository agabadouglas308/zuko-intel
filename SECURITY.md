# ZukoIntel — Security Model

This document describes the threat model, the security controls in
place, and the practices that keep the platform safe to operate.

---

## Scope

ZukoIntel is a governance and mission-management layer for autonomous
systems. It does not control motors or actuators directly. It plans,
authorizes, and monitors missions, and forwards commands to compliant
flight controllers over MAVLink.

It also models counter-UAS effectors — RF jamming, GNSS spoofing, laser
dazzle, net capture, HPM, and kinetic intercept — as declared vehicle
capabilities. Effector release is governed by an eight-tier rules-of-
engagement ladder, and that authorization chain is part of this threat
model: the assets include the decision of whether an effector may fire,
not only the platform that carries it.

The security model must protect:

1. The platform itself (backend, database, frontend).
2. The audit trail (who did what, when).
3. The command channel to vehicles.
4. Any credentials or secrets used to access external services.

---

## Threat Model

### Assets
- User accounts and their roles.
- Mission plans, tasks, and events.
- Approval records and audit logs.
- Vehicle identity and telemetry.
- API credentials (GROQ, database, JWT signing key).
- The MAVLink command channel.

### Adversaries
- External attacker with network access to the backend.
- Malicious insider with a low-privilege account.
- Compromised tool submitted to the sandbox.
- Stolen or leaked API credentials.
- Replay or tampering of the MAVLink channel.

### What Is Out of Scope
- Nation-state level physical access.
- Supply chain compromise of Docker or the OS.
- Zero-day vulnerabilities in Python, FastAPI, or PostgreSQL.
- Radio-frequency jamming or spoofing of a real drone's RC link.
- Physical theft of a real drone.
- Autonomous engagement: a machine deciding on its own to apply an
  effector. Every effector release must sit inside a mission a human
  authorized, pass PCS validation, and clear the ROE ladder.
- Physical effector hardware. This repository ships no driver for a real
  effector; effector commands terminate in the simulator.

---

## Authentication

### Identity
- Public registration creates operator accounts only. Privileged roles
  must be assigned through a controlled administrator provisioning path.
- Passwords are hashed with PBKDF2-SHA256.
- Login exchanges credentials for a JWT signed with the server's
  SECRET_KEY.

### Password Policy
- Minimum 8 characters.
- Must contain an uppercase letter, a lowercase letter, and a digit.
- Policy is enforced in backend/routes/auth.py at registration.

### Session Tokens (JWT)
- Algorithm: HS256 (configurable).
- Expiry: 480 minutes (8 hours) by default, configurable with
  ACCESS_TOKEN_EXPIRE_MINUTES. 30 minutes is recommended in production.
- Subject claim: the username.
- Role claim: the user's role, used for RBAC checks.

### Login Rate Limiting
- 5 failed attempts per (username, client_ip) within 5 minutes.
- Lockout duration: 15 minutes.
- State is cached in memory and persisted in the database when available.

### WebSocket Authentication
- WebSockets do not accept the JWT directly in the URL.
- Instead, the client calls POST /auth/ws-ticket to obtain a
  single-use, 30-second ticket.
- The ticket is consumed on connect; replay attempts are rejected
  with a 1008 policy violation.

---

## Authorization

### Roles
- admin: full access, can approve missions, change config, delete
  tools, read the audit log.
- approver: can approve missions and read the audit log. Cannot
  delete tools or change config.
- operator: can create and execute missions, use tools, and view
  state.

### Enforcement
- Route-level: FastAPI dependencies require_role("admin") or
  require_role("approver") gate sensitive endpoints.
- Tool-level: the ToolPermission table maps (tool_id, role) to
  allowed / requires_approval.
- Mission-level: the policy service assigns a risk level and an
  approver_roles list; the approval endpoint enforces it.
- Mission reads and control operations are scoped to the caller's tenant;
  legacy rows without a tenant are visible only to their creator.
- A requester cannot approve or deny their own approval request. The
  mission-specific approval route allows an admin to approve their own
  mission only when `DEBUG=true`, for local development; self-denial remains
  prohibited.
- MFA setup and disable require password reauthentication; disabling an
  active MFA factor also requires its current TOTP code.

### Approval Workflow
- Any action that the policy service marks as requiring approval
  generates an ApprovalRequest row.
- The request records requester_id, approver_id, action_type,
  action_details, status, and resolved_at.
- Approvers can approve or deny; the mission does not proceed until
  an authorized approver acts.

---

## Endpoint Rate Limiting

Per-user, per-category token buckets applied as middleware:

| Category  | Limit        | Endpoints                    |
|-----------|--------------|------------------------------|
| missions  | 600 / minute | /missions, /mission          |
| sim       | 600 / minute | /sim                         |
| sandbox   | 60 / minute  | /sandbox                     |
| agent     | 30 / minute  | /agent, /tool                |
| default   | 600 / minute | all other authenticated paths|

Exempt: /auth, /health, /docs, /openapi, /audit.

On 429, the Retry-After header indicates how many seconds to wait.

---

## Sandbox Isolation

Untrusted code is executed inside Docker containers with strict limits:

- Execution is disabled by default (`SANDBOX_ENABLED=false`).

- Network: --network none.
- CPU: 0.5 cores.
- Memory: 256 MB.
- Processes: pids-limit 64.
- File handles: ulimit nofile=256.
- Filesystem: read-only container root with a restricted temporary filesystem.
- Linux capabilities are dropped and privilege escalation is disabled.
- Non-root user mapped to the host UID to avoid permission escapes.

Every execution is persisted to sandbox_executions with the user,
tool, parameters, and outcome.

---

## Audit Trail

The application currently has two audit mechanisms, but they are not
consistently written as parallel records:

1. logs/audit.jsonl (append-only, local disk).
2. audit_logs table in PostgreSQL.

Each entry records:

- timestamp
- action (e.g., MISSION_APPROVED, FAILSAFE_TRIGGERED)
- user_id (when applicable)
- mission_id (when applicable)
- details (structured payload)

The `/audit` endpoint reads the database table. The hash-chained file
logger is used by selected application paths. Audit coverage, tenant
scoping, and durable write behavior must be verified for each deployment;
this mechanism alone is not an immutable or independently replicated audit
service.

---

## Secrets Management

- All secrets live in .env, which is gitignored.
- Nothing sensitive is committed to the repository.
- Every module reads secrets via os.getenv.
- The CI uses dummy secrets so builds do not require real credentials.

Rotation guidance:
- Rotate SECRET_KEY periodically. All existing JWTs become invalid;
  users must re-authenticate.
- Rotate GROQ_API_KEY if it may have leaked. Regenerate from the
  provider console.
- Change the default admin password immediately after first login.

A pre-commit hook (detect-private-key) blocks accidental commits of
private keys.

---

## Network Security

### CORS
- Allowed origins are read from ALLOWED_ORIGINS in .env.
- The default is localhost:5173 and 127.0.0.1:5173.
- Methods and headers are restricted; wildcards are not used.

### Security Headers
Every HTTP response includes:

- X-Content-Type-Options: nosniff
- X-Frame-Options: DENY
- Referrer-Policy: strict-origin-when-cross-origin
- Permissions-Policy: geolocation=(), camera=(), microphone=(), ...
- Strict-Transport-Security: max-age=31536000; includeSubDomains
- Content-Security-Policy: default-src 'self'; the allow-list covers
  only the tile, weather, and airspace domains the dashboard uses.

Known gap: the current `script-src` still permits `'unsafe-inline'` and
`'unsafe-eval'` so the Vite dev server keeps working. Tighten this in
`backend/middleware/security_headers.py` before a production deployment.

### WebSocket
- WebSockets require a single-use ticket.
- Ticketed connections are bound to the requesting user.

---

## MAVLink Channel

MAVLink has no built-in authentication. Current mitigations:

- The bridge binds to 127.0.0.1 (loopback) by default, so only local
  processes can reach it.
- To accept external GCS connections, change the binding in
  src/mavlink/bridge.py to 0.0.0.0 and place the link inside a VPN or
  an encrypted tunnel.
- Never expose a MAVLink UDP port to the public internet.

For real hardware deployment:
- Use a dedicated RF link separate from the internet.
- Enable MAVLink 2 signing if the flight controller supports it.

---

## Input Validation

- All request bodies are validated by Pydantic models.
- Length, pattern, and payload-size limits are enforced at the schema
  level (e.g., mission name max 120 chars, objective max 1000).
- Database queries use SQLAlchemy with bound parameters; raw SQL is
  not used anywhere.
- File paths used by the sandbox are generated server-side; user input
  is never interpolated into shell commands.

---

## Dependency and CI Security

- Dependencies are pinned in requirements.txt.
- The CI runs pytest and a frontend type-check on every push.
- A pre-commit hook runs detect-private-key, check-yaml, and file
  integrity checks.
- Dependabot can be enabled on GitHub to flag vulnerable dependencies.

Recommended: enable Dependabot alerts and security advisories in the
GitHub repository settings.

---

## Incident Response

### Suspected credential leak
1. Rotate the affected secret immediately in .env.
2. Restart the backend.
3. Audit /audit for unexpected activity in the last 24 hours.
4. Notify affected users.

### Suspected account compromise
1. Change the user's password.
2. Revoke active JWTs by rotating SECRET_KEY (forces all users to
   re-authenticate).
3. Review audit logs for actions taken by that user.

### Suspected sandbox escape
1. Stop the backend to halt new sandbox jobs.
2. Inspect logs/sandbox_outputs and sandbox_executions for the
   offending payload.
3. Patch the sandbox image and rebuild.
4. Re-enable.

### Suspected MAVLink tampering
1. Disconnect the bridge (stop the backend, or delete all vehicles).
2. Inspect the audit log for unexpected command events.
3. Verify the network path to the flight controller.
4. Rebind to a trusted transport before resuming.

---

## What Is Not Yet Implemented

The following are on the roadmap and are called out here so they are
not mistaken for present guarantees:

- Roles table (roles are strings today; no user-editable role list).
- JWT key rotation with a kid header.
- Sessions list and revocation endpoint.
- mTLS between the backend and the sandbox service.
- MAVLink 2 signing.
- Hardware root of trust (TPM) for device identity.

TOTP multi-factor authentication and database-write-through login rate
limiting are implemented; see `backend/routes/auth.py` and
`backend/services/auth_rate_limiter.py`.

These will be added as the platform matures and before any
defence-grade deployment.

---

## Reporting a Vulnerability

If you discover a security issue, do not open a public issue.

Contact the maintainers directly. Include:

- A description of the issue.
- Steps to reproduce.
- Potential impact.
- Any suggested fix.

You will receive an acknowledgement within 48 hours.

---

## Dependency policy

ZukoIntel pins its dependency set twice:

- **`requirements.txt`** — top-level, human-readable, deliberately
  unpinned. This is what developers edit.
- **`requirements.lock`** — full transitive closure, exact versions,
  generated by `pip freeze` against the venv that last passed the test
  suite. **This is what CI installs and what production deploys.**

### Updating dependencies

     source venv312/bin/activate
     pip install -r requirements.txt          # pick up changes
     pytest -q                                # prove nothing broke
     pip freeze --exclude-editable > requirements.lock
     git add requirements.txt requirements.lock
     git commit -m "chore(deps): update dependency set"

CI job `pip-lock-consistency` fails any PR where `requirements.lock`
does not match a fresh freeze against `requirements.txt`.

### CVE scanning

Every push, every PR, and every Monday at 06:00 UTC:

     pip-audit -r requirements.lock --strict --severity high

The scan reports all severities but fails CI only on **high** or
**critical**. Lower severities are visible in the log but do not block.

Run it locally:

     ./scripts/audit.sh

### When a CVE blocks a release

1. Dependabot opens a PR within hours of an advisory.
2. Review and merge — the lock regenerates, CI re-runs `pip-audit`.
3. If no fixed version exists upstream:
   - Confirm the vulnerable code path is not reachable in ZukoIntel.
   - Document the justification in a PR comment and merge with an
     explicit `pip-audit` allowlist entry (`.pip-audit.toml`).
   - Re-evaluate on the next scan.

Do **not** silently silence a `pip-audit` failure. A ministry security
reviewer will run the same command and expect an auditable rationale,
not a `--ignore-vuln` flag with no explanation.

### Known acceptable risks

Two vulnerabilities in the dependency set have been reviewed and
accepted. Each has a written rationale in `scripts/audit.sh`. Remove
the `--ignore-vuln` entry when the underlying issue is resolved.

| ID | Package | Why accepted |
|----|---------|--------------|
| PYSEC-2026-1325 | ecdsa | Timing side-channel on ECDSA P-256 signing. ZukoIntel uses HS256 only; `ecdsa` is a transitive dep we never invoke. Upstream marks side-channels out of scope. |
| CVE-2026-85394 | python-jose | HS256 key-confusion when `algorithms=` is omitted. ZukoIntel passes `algorithms=` explicitly in `auth.py` and `middleware/tenant.py`. Mitigated in code. |

**Planned migration (Tier 1):** replace `python-jose` with `pyjwt`,
which is actively maintained and does not carry these issues. This
removes both `python-jose` and its transitive `ecdsa` dependency.

# ZukoIntel

**A governed autonomous mission control platform.**

ZukoIntel is a software platform for planning, authorizing, executing, monitoring, and auditing autonomous missions across one or more vehicles. It sits between human operators and autonomous systems as a governance layer: no consequential action executes without identity, permission, approval, and audit.

The long-term target is a hardware-agnostic command platform for fleets of autonomous systems. This repository contains the software layers: mission engine, governance, sandbox, agent, simulation, perception, capability/rules-of-engagement, fleet coordination, and operator dashboard.

---

## Table of Contents

- [Why ZukoIntel](#why-zukointel)
- [Architecture](#architecture)
- [Features](#features)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Running the Platform](#running-the-platform)
- [Usage](#usage)
- [Testing](#testing)
- [Security Model](#security-model)
- [Roadmap](#roadmap)
- [Status](#status)
- [License](#license)

---

## Why ZukoIntel

Most autonomous systems projects fall into one of two traps:

1. **Demos with no governance.** A drone flies a scripted path with no permission model, no audit trail, no recovery logic.
2. **AI that trusts itself.** A language model is given direct authority over hardware with no deterministic safety envelope.

ZukoIntel takes a different position:

- **Governance precedes capability.** Every action is gated by authentication, authorization, risk classification, and (where required) human approval.
- **The AI advises, the deterministic engine decides.** An HTN planner produces the critical path. A Predictive Constraint Solver mathematically validates it. The LLM only proposes alternatives and explains violations.
- **Hardware is abstracted.** The mission logic is unchanged whether the target is a Python simulator, a ROS 2 node, PX4 SITL, or a physical drone.
- **Audit is a first-class citizen.** Every mission event, approval, tool invocation, and sandbox execution is persisted and queryable.
- **Effect is declared, then gated.** Counter-UAS effectors (RF jam, GNSS spoof, laser dazzle, net capture) exist only on vehicles whose capability profile declares them, and are released through an eight-tier rules-of-engagement ladder. Kinetic release is disabled by default.

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│  Operator Dashboard (React + Vite + Leaflet)                     │
│  Login · Missions · Live Events · Vehicle Map                    │
└───────────────────────────┬──────────────────────────────────────┘
                            │ HTTPS + WebSocket
                            ▼
┌──────────────────────────────────────────────────────────────────┐
│  FastAPI Backend                                                 │
│                                                                  │
│  ┌──────────────────┐  ┌──────────────────┐  ┌────────────────┐  │
│  │  Auth + RBAC     │  │  Approval        │  │  Audit Query   │  │
│  │  JWT · Rate      │  │  Workflow        │  │  /audit        │  │
│  │  Limiting        │  │                  │  │                │  │
│  └──────────────────┘  └──────────────────┘  └────────────────┘  │
│                                                                  │
│  ┌─────────────────────────────────────────────────────────────┐ │
│  │  Mission Control Engine (MCE)                               │ │
│  │  ┌─────────────┐  ┌─────────────┐  ┌────────────────────┐  │ │
│  │  │  HTN        │  │  Predictive │  │  LLM Advisor       │  │ │
│  │  │  Planner    │  │  Constraint │  │  (GROQ)            │  │ │
│  │  │  (inspect,  │  │  Solver     │  │  interpret +       │  │ │
│  │  │  patrol,    │  │  (pre-flight│  │  mitigation        │  │ │
│  │  │  search,    │  │  + in-flight│  │  suggestions       │  │ │
│  │  │  deliver)   │  │  energy +   │  │                    │  │ │
│  │  │             │  │  geofence + │  │                    │  │ │
│  │  │             │  │  battery)   │  │                    │  │ │
│  │  └─────────────┘  └─────────────┘  └────────────────────┘  │ │
│  └─────────────────────────────────────────────────────────────┘ │
│                                                                  │
│  ┌──────────────────┐  ┌──────────────────┐  ┌────────────────┐  │
│  │  Agent           │  │  Governed        │  │  Simulation    │  │
│  │  (tool registry  │  │  Sandbox         │  │  Platform      │  │
│  │  + GROQ intent)  │  │  (Docker, RBAC,  │  │  (kinematic    │  │
│  │                  │  │  rate limit,     │  │  vehicles,     │  │
│  │                  │  │  audit)          │  │  WebSocket)    │  │
│  └──────────────────┘  └──────────────────┘  └────────────────┘  │
└───────────────────────────┬──────────────────────────────────────┘
                            │
                            ▼
┌──────────────────────────────────────────────────────────────────┐
│  PostgreSQL (missions · tasks · events · approvals · audit)      │
│  Docker (sandbox isolation)                                      │
└──────────────────────────────────────────────────────────────────┘
```

---

## Features

### Mission Control
- HTN planner with deterministic task decomposition
- Ten mission templates: `inspect`, `patrol`, `search`, `deliver`, `perimeter`, `grid_scan`, `waypoint_list`, `survey`, `response`, `custom` — each with its own deterministic planner, and each tested in `tests/test_htn_planner.py`
- Predictive Constraint Solver with battery, geofence, altitude, and health checks
- **Enforced** pre-flight: blocking violations reject creation (422) and are re-checked at approval and execution; an admin override requires a reason and is audited
- In-flight re-validation every 2 seconds
- Pause holds position and stops the task clock; resume re-issues the interrupted command
- Single-vehicle and multi-vehicle execution (parallel sub-plans via `asyncio.gather`)
- Live mission event stream over WebSocket

### Governance & Security
- JWT authentication with password hashing (PBKDF2-SHA256)
- Role-based access control (admin, operator, approver, commander)
- Login rate limiting (5 failures → 15-minute lockout)
- Human-in-the-loop approval workflow (pending → approved/denied)
- Full audit trail in PostgreSQL and JSONL
- Queryable audit log endpoint

### Counter-UAS & Rules of Engagement
- Per-vehicle capability profiles: mobility, sensors, actuators, effectors
- Effector metadata: category, lethality class, minimum ROE tier, range,
  immutable prohibitions (e.g. `civilian_airspace`, `personnel`)
- Eight-tier response ladder — observe, report, track, warn, contain,
  non-kinetic, kinetic, disengage — each with a declared authority level
- Policy templates: critical infrastructure, border security, conservation,
  search-and-rescue
- Kinetic tier (6) is disabled by default and requires commander + legal
  authority; policies clamp escalation with `max_authorized_tier`
- Pre-flight PCS validates every effector task against the vehicle profile and
  the mission's authorization tier; a missing tier is treated as tier 0
  (strictest)
- Decision audit chains link perception → understanding → proposed action →
  authorization → outcome
- Multi-signature approvals: tiers 4/5 require 1 `approver`/`commander`, tier 6
  requires `TIER6_REQUIRED_SIGNATURES` commander signatures (default 1; set 2+
  for dual control); a deny is an immediate veto and tiers 5–6 cannot be signed
  by the requester
- Request a higher tier from the API with `constraints.authorization_tier`
  (0–7); tiers ≥5 need an admin/commander requester and dictate the signature
  requirements. Commanders may also execute/pause/abort missions.
- Effector release is a separate governed action per effect: it needs its own
  commander approval, passes declared-effector / range / tier / prohibition
  checks, and terminates in the dry-run adapter unless
  `EFFECTOR_HARDWARE_ENABLED=true` and a reviewed adapter is registered
- Response plans record the ROE's **requested** action separately from the
  **planned** action; the template is observe/follow only and never releases an
  effector implicitly
- Standing authority is advisory by default: set
  `AUTO_APPROVE_WITHIN_STANDING_AUTHORITY=true` to let tier-2 responses
  auto-approve (audited as `standing_authority`)

### Agent & Sandbox
- Tool registry with GROQ-based intent interpretation
- Governed Docker sandbox with:
  - CPU / memory / process / file-handle limits
  - Network isolation
  - Per-user rate limiting (token bucket)
  - Concurrency control (semaphore)
  - Role-based tool permissions
  - Every execution persisted to `sandbox_executions`

### Perception
- Frame-based pipeline: source -> detector -> projector -> emitter
- Pluggable sources: synthetic, video file, webcam
- Pluggable detectors:
  - `null` — baseline
  - `motion` — OpenCV background subtraction
  - `haar` — OpenCV Haar frontal-face detection
  - `hog` — OpenCV HOG + SVM pedestrian detection
  - `yolo` — Ultralytics YOLOv8n, COCO classes (person, vehicle)
  - Custom drone detector — trained via `scripts/train_drone_detector.py`
- Pluggable emitters: HTTP, JSONL, in-process callable
- Pixel-to-local-NED projection using a pinhole model
- Feeds the existing `/perception/events` API directly

### Simulation
- Lightweight kinematic quadcopter simulator
- Commands: takeoff, navigate, hover, land, RTL, abort, reset
- Failure injection: GPS loss, motor failure
- Battery drain model with per-status rates
- 7-state Extended Kalman Filter for state estimation
- Explicit uncertainty tracking (position, altitude, heading)
- Graceful sensor dropout with covariance growth
- REST + WebSocket APIs

### External World Integration
- Real geography: WGS-84 origin, dynamic lat/lng/alt telemetry
- Live weather from Open-Meteo (wind, temperature, visibility)
- Real airspace: airports (OurAirports), live aircraft (OpenSky), restricted zones
- Sensor realism: noisy GPS, drifting barometer, biased compass, Sim2Real gap visible
- MAVLink protocol bridge: QGroundControl / Mission Planner compatible

### Operator Dashboard
- Dark-themed React 19 + Tailwind v4 UI
- Login, dashboard, missions list, mission detail, mission creation
- Approve / Execute / Pause / Resume / Abort buttons
- Live event timeline
- Vehicle CRUD with live Leaflet map
- Per-vehicle telemetry cards

---

## Tech Stack

### Backend
| Layer | Technology |
|-------|-----------|
| Language | Python 3.12 |
| API | FastAPI, Uvicorn, Pydantic v2 |
| Database | PostgreSQL 16 (via Docker), SQLAlchemy 2 |
| Auth | python-jose (JWT), passlib (PBKDF2-SHA256) |
| LLM | GROQ API (free tier) |
| Sandbox | Docker |
| Testing | pytest |

### Frontend
| Layer | Technology |
|-------|-----------|
| Framework | React 19 + TypeScript |
| Build | Vite |
| Styling | Tailwind CSS v4 |
| Routing | react-router-dom |
| HTTP | axios (with interceptors) |
| Icons | lucide-react |
| Map | Leaflet + CARTO dark tiles |

### Infrastructure
| Layer | Technology |
|-------|-----------|
| Containers | Docker, docker-compose |
| Database | PostgreSQL 16 |
| Secrets | `.env` (gitignored) |

---

## Project Structure

```
zuko_intel/
├── backend/                     # FastAPI application
│   ├── main.py                  # App entry, lifespan, middleware, routers
│   ├── config.py                # Settings + production safety checks
│   ├── database.py              # SQLAlchemy engine + session
│   ├── models.py                # ORM models (missions, vehicles, approvals,
│   │                            #   audit, tenants, tracks, fleets, users)
│   ├── dependencies.py          # require_role() helper
│   ├── approval_agent.py        # ApprovalService (DB-backed)
│   ├── middleware/              # Security headers
│   ├── routes/                  # 21 route modules: auth, missions, approval,
│   │                            #   audit, sandbox, agent, simulation, fleet,
│   │                            #   perception, tracks, policy,
│   │                            #   reaction_policy, compliance, nations,
│   │                            #   i18n, sso_admin, system
│   └── services/                # MCE, sandbox, allocation, failsafe, recovery,
│                                #   reaction policy, perception, tracks,
│                                #   weather, airspace, solar, geo, tenancy,
│                                #   auth rate limiter
│
├── src/                         # Core logic (imported by backend)
│   ├── mce/                     # core, htn, pcs, llm, cli
│   ├── capability/              # CapabilityProfile, EffectorProfile, presets
│   ├── perception/              # sources, detectors, projector, emitters
│   ├── simulation/              # kinematic vehicle, sensors, EKF
│   ├── mavlink/                 # UDP MAVLink bridge + conversions
│   ├── fleet/                   # deconfliction engine, swarm policy
│   ├── tracks/                  # Track lifecycle
│   ├── compliance/              # Deployment compliance claims
│   ├── c2/                      # C2 event ingest (null | file | http)
│   ├── agent/ + agent_runtime/  # Tool registry, flight-agent backends
│   ├── sandbox/ + governance/   # Sandbox manager, audit logger, authorizer
│   └── tenancy/ sso/ i18n/ nations/ system/ util/
│
├── frontend/                    # React dashboard
│   ├── src/
│   │   ├── api.ts               # Axios with auth interceptors
│   │   ├── auth.tsx             # AuthContext + useAuth
│   │   ├── App.tsx              # Router
│   │   ├── components/Layout.tsx
│   │   └── pages/               # Dashboard, Missions, MissionDetail,
│   │                            #   MissionNew, MissionDebrief, DecisionDebrief,
│   │                            #   DecisionChains, Vehicles, Fleet, Perception,
│   │                            #   PerceptionDetail, PoliciesList, PolicyDetail,
│   │                            #   ThreatMap, Login, SSOCallback
│   ├── vite.config.ts           # Proxy to backend on :8001
│   └── package.json
│
├── tests/                       # pytest suite — 695 tests
├── alembic/                     # Database migrations
├── scripts/                     # create_admin, migrate, verify_audit_chain,
│                                #   train_drone_detector
├── docker/                      # Sandbox Dockerfile
├── docker-compose.yml           # PostgreSQL
├── requirements.txt
├── pytest.ini
├── run_backend.sh               # Start FastAPI on :8001
├── sandboxctl                   # Sandbox CLI
├── test_all_missions.sh         # End-to-end mission test
└── .gitignore
```

---

## Prerequisites

- **Fedora** (or another Linux distro with Docker)
- **Python 3.12** (`python3.12 --version`)
- **Docker** (for PostgreSQL and sandbox execution)
- **Node 20+** (`node --version`)
- **GROQ API key** — free tier at https://console.groq.com/keys

---

## Installation

### 1. Clone

```bash
git clone https://github.com/YOUR_USERNAME/zuko-intel.git
cd zuko-intel
```

### 2. Create virtual environment

```bash
python3.12 -m venv venv312
source venv312/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Start PostgreSQL

```bash
docker-compose up -d
docker update --restart unless-stopped zuko_postgres
```

### 4. Configure environment

```bash
cat > .env << 'ENVEOF'
DATABASE_URL=postgresql+psycopg://zuko:zuko123@localhost:5432/zuko_intel
SECRET_KEY=change-this-to-a-long-random-string
ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30
APP_NAME=ZukoIntel
DEBUG=true
GROQ_API_KEY=your-groq-key-here
GROQ_MODEL=mixtral-8x7b-32768
# Only needed when the backend listens somewhere other than :8001,
# or when it runs behind a proxy / in a container.
# MCE_API_BASE=http://127.0.0.1:8001
ENVEOF
```

Replace `GROQ_API_KEY` with your real key.

### 5. Build the sandbox image

```bash
docker build -t zuko-sandbox:latest -f docker/sandbox.Dockerfile .
```

### 6. Build the frontend

```bash
cd frontend
npm install
cd ..
```

---

## Running the Platform

You need **two terminals**.

### Terminal 1 — Backend

```bash
cd ~/zuko_intel
source venv312/bin/activate
./run_backend.sh
```

Backend listens on `http://localhost:8001`.

### Terminal 2 — Frontend

```bash
cd ~/zuko-intel/frontend
npm run dev
```

Frontend listens on `http://localhost:5173`.

### First-run setup

Self-registration (`POST /auth/register`) always creates an `operator`; it
cannot grant admin, whatever `role` you send in the request. Create the first
admin directly against the database:

```bash
source venv312/bin/activate

# Interactive (prompts for a password)
python3 scripts/create_admin.py

# Non-interactive, for provisioning scripts
ZUKO_ADMIN_USER=admin ZUKO_ADMIN_PASSWORD='ChangeMe123' \
  python3 scripts/create_admin.py
```

Passwords must be at least 8 characters and contain an uppercase letter, a
lowercase letter, and a digit — `admin123` is rejected by policy.

The backend creates its own `system_mce` service account on first boot, so
there is no manual step for it. Then open **http://localhost:5173** and sign in.

---

## Usage

### Via the operator dashboard

1. Create a vehicle on the **Vehicles** page
2. Go to **Missions → + New Mission**
3. Enter an objective like *"Inspect a point 30 meters north at 10 meters altitude"*
4. Leave "Use LLM advisor" checked
5. Create, approve, execute
6. Watch live events stream in real time

### Via the CLI

```bash
source venv312/bin/activate

# Create a mission via natural language
./src/mce/cli/zukoctl.py mission create \
  --name "Inspect Test" \
  --objective "Inspect a point 30 meters north"

# Approve, execute, watch
./src/mce/cli/zukoctl.py mission approve <MID>
./src/mce/cli/zukoctl.py mission execute <MID>
./src/mce/cli/zukoctl.py mission watch <MID>
```

### Via the raw API

```bash
TOKEN=$(curl -s -X POST http://localhost:8001/auth/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=admin&password=ChangeMe123" | \
  python3 -c "import sys, json; print(json.load(sys.stdin)['access_token'])")

curl -X POST http://localhost:8001/missions \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "API Mission",
    "objective": "Patrol a square perimeter",
    "mission_type": "patrol",
    "parameters": {"waypoints": [{"x":30,"y":0},{"x":30,"y":30},{"x":0,"y":30}]},
    "use_llm": false
  }'
```

Full OpenAPI docs at **http://localhost:8001/docs**.

---

## Testing

### Unit tests

```bash
source venv312/bin/activate
pytest
```

Expected: **695 collected**, with 690 passing and 5 skipped. The two
slow YOLO tests run by default; `pytest -m "not slow"` runs 688.

The suite runs against a throwaway SQLite file at `/tmp/zuko_test.db`, so no
PostgreSQL or Docker is needed to run it. The skipped tests are environment
dependent: most are OpenCV classical-API tests that skip on OpenCV 5.x, and one
YOLO test skips if it cannot download its sample image.

### End-to-end mission test

```bash
./test_all_missions.sh
```

Runs all four mission types against the simulator, prints a summary for each.

### Clean install (Postgres, production settings)

```bash
source venv312/bin/activate
./scripts/verify_clean_install.sh
```

Drops and recreates a scratch database, migrates it from zero, checks the
migrated schema against the models, boots with `DEBUG=false` and the
production config validator, and flies an inspect mission approved by a second
admin. Pass `CLEAN_DB`, `CLEAN_PORT`, or `KEEP_DB=1` to override its defaults.
It never touches the development database.

---

## Security Model

ZukoIntel treats governance as the primary layer, not a bolt-on.

| Concern | Implementation |
|---------|---------------|
| **Identity** | JWT with password hashing (PBKDF2-SHA256) |
| **Authentication** | `OAuth2PasswordBearer` + `get_current_user` dependency |
| **Authorization** | `require_role("admin")` style dependencies; per-tool role permissions |
| **Approval** | Every mission and every approval-required tool creates an `ApprovalRequest` row |
| **PCS enforcement** | Blocking violations reject creation, approval, and execution; overrides need an admin, a reason, and an audit event |
| **Vehicle leasing** | A mission leases its vehicles; a second mission on the same airframe gets 409 until the first reaches a terminal state |
| **Brute-force protection** | Failed logins are rate-limited per (username, client_ip) |
| **Sandbox isolation** | Docker with `--network none`, CPU/memory/process/file limits |
| **Secrets** | `.env` (gitignored); all secrets read via `os.getenv` |
| **Audit trail** | Every mission event, sandbox execution, and approval written to PostgreSQL and `logs/audit.jsonl` |
| **MFA** | TOTP (`pyotp`), secret encrypted at rest with the KEK |
| **Effector release** | Declared per vehicle with a minimum ROE tier; PCS rejects tasks the vehicle cannot carry; reaction policy clamps the tier |
| **Input validation** | Strict Pydantic models with length, pattern, and payload-size limits |

**What ZukoIntel does NOT do:** fly the vehicle or drive motors directly — low-level control belongs to the flight controller (PX4 / ArduPilot). The AI never holds authority over hardware or mission state: it proposes, the deterministic PCS validates, and the rules-of-engagement ladder sets what authority a response tier requires. Counter-UAS effectors are declared per vehicle and released only through that ladder, with the kinetic tier disabled by default. Autonomous engagement — a machine deciding on its own to apply an effector — is out of scope.

---

## Roadmap

| Stage | Description | Status |
|-------|-------------|--------|
| 0 | Core platform (CLI, mission validation, PostgreSQL) | Done |
| 1 | Action sandbox (Docker isolation, resource limits) | Done |
| 2 | Agent + capability system (GROQ, tool registry) | Done |
| 3 | Governance + security core (JWT, RBAC, approval) | Done |
| 4 | Action sandbox formal integration | Done |
| 5 | Simulation platform (kinematic vehicles) | Done |
| 6 | Mission Control Engine + intelligence | Done |
| 7 | Capability model + mock vehicle backends | Done |
| 8 | AirLink envelope + transport abstraction | Done |
| 9 | Flight agent + mission cache + state sync | Done |
| 10 | Perception API + Understanding + Digital ROE | Done |
| 11 | Decision audit chains (perception to outcome) | Done |
| 12 | Perception producer (source / detector / emitter) | Done |
| 13 | EKF state estimation (7-state, uncertainty-aware) | Done |
| 14 | Decision chain closure on all terminal paths | Done |
| 15 | ROS 2 robotics middleware | Deferred (hardware) |
| 16 | PX4 SITL + Gazebo | Deferred (hardware) |
| 17 | Real perception models (YOLO + OpenCV classical) | Done |
| 18 | Multi-system fleet deconfliction | Done |
| 19 | Hardware-in-the-loop | Deferred (hardware) |
| 20 | First physical prototype (X500 V2 + Pixhawk 6C) | Planned |

**Software-only additions completed:**
- CLI + WebSocket + all four mission types verified end-to-end
- Automated test suite (695 tests)
- Security hardening (rate limiting, input validation, audit query)
- Multi-vehicle mission executor
- Operator dashboard with live map
- Fleet deconfliction + swarm policy, wired into the MCE

---

## Status

The software platform is **functional and tested end-to-end** on a simulated
vehicle (690 passing tests). Robotics and hardware stages are deferred until
access to appropriate compute and physical hardware is available.

**Scope.** ZukoIntel is a governance and mission-management layer — not a
flight controller, and not an autonomous weapon. It models counter-UAS
effectors (RF jamming, GNSS spoofing, laser dazzle, net capture, HPM, kinetic
intercept) as declared vehicle capabilities so that any release can be
authorized, clamped by policy, and audited. Kinetic release is disabled by
default: tier 6 requires commander + legal authority, and every shipped policy
template prohibits it outright. An effector task must pass PCS validation
against the vehicle profile and the mission's authorization tier, and must
belong to a mission a human approved. Autonomous targeting and autonomous
engagement are explicitly out of scope.

---

## License

All rights reserved.

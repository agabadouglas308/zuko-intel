# ZukoIntel

**A governed autonomous mission control platform.**

ZukoIntel is a software platform for planning, authorizing, executing, monitoring, and auditing autonomous missions across one or more vehicles. It sits between human operators and autonomous systems as a governance layer: no consequential action executes without identity, permission, approval, and audit.

The long-term target is a hardware-agnostic command platform for fleets of autonomous systems. This repository contains the software layers: mission engine, governance, sandbox, agent, simulation, and operator dashboard.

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
- Four mission templates: `inspect`, `patrol`, `search`, `deliver`
- Predictive Constraint Solver with battery, geofence, altitude, and health checks
- In-flight re-validation every 2 seconds
- Automatic pause + LLM mitigation suggestion on constraint violation
- Single-vehicle and multi-vehicle execution (parallel sub-plans via `asyncio.gather`)
- Live mission event stream over WebSocket

### Governance & Security
- JWT authentication with password hashing (PBKDF2-SHA256)
- Role-based access control (admin, operator, approver)
- Login rate limiting (5 failures → 15-minute lockout)
- Human-in-the-loop approval workflow (pending → approved/denied)
- Full audit trail in PostgreSQL and JSONL
- Queryable audit log endpoint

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
├── backend/                    # FastAPI application
│   ├── main.py                 # App entry, router registration, lifespan
│   ├── config.py               # Settings loaded from .env
│   ├── database.py             # SQLAlchemy engine + session
│   ├── models.py               # All ORM models
│   ├── dependencies.py         # require_role() helper
│   ├── approval_agent.py       # ApprovalService (DB-backed)
│   ├── services/
│   │   ├── sandbox_service.py  # Governed sandbox wrapper
│   │   ├── simulation_service.py # VehicleSimulator manager
│   │   └── mce_service.py      # Mission Control Engine executor
│   └── routes/
│       ├── auth.py             # /auth/login, /auth/register, /auth/me
│       ├── missions_new.py     # /missions/*, /missions/{id}/ws
│       ├── approval.py         # /approval/*
│       ├── sandbox.py          # /sandbox/execute
│       ├── agent.py            # /agent/ask, /tool/*
│       ├── simulation.py       # /sim/vehicles/*
│       ├── audit.py            # /audit
│       └── health.py           # /health
│
├── src/                        # Core mission logic (imported by backend)
│   ├── mce/
│   │   ├── core/               # Mission, Waypoint, StateMachine
│   │   ├── htn/                # HTNPlanner (legacy) + MissionHTNPlanner
│   │   ├── pcs/                # PredictiveConstraintSolver + MissionPCS
│   │   ├── llm/                # MissionAdvisor (GROQ)
│   │   └── cli/                # zukoctl CLI
│   ├── sandbox/                # SandboxManager, SandboxConfig
│   ├── governance/             # AuditLogger, Authorizer
│   ├── agent/                  # Agent (GROQ intent → tool)
│   └── simulation/             # VehicleSimulator
│
├── frontend/                   # React dashboard
│   ├── src/
│   │   ├── api.ts              # Axios with auth interceptors
│   │   ├── auth.tsx            # AuthContext + useAuth
│   │   ├── App.tsx             # Router
│   │   ├── components/Layout.tsx
│   │   └── pages/
│   │       ├── Login.tsx
│   │       ├── Dashboard.tsx
│   │       ├── Missions.tsx
│   │       ├── MissionDetail.tsx
│   │       ├── MissionNew.tsx
│   │       └── Vehicles.tsx
│   ├── vite.config.ts          # Proxy to backend on :8001
│   └── package.json
│
├── tests/                      # pytest suite
│   ├── test_htn_planner.py
│   ├── test_pcs.py
│   └── test_approval_workflow.py
│
├── docker/                     # Dockerfiles
│   └── sandbox.Dockerfile
├── docker-compose.yml          # PostgreSQL
├── requirements.txt
├── pytest.ini
├── run_backend.sh              # Start FastAPI on :8001
├── sandboxctl                  # Sandbox CLI
├── test_all_missions.sh        # End-to-end mission test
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
cd ~/zuko-intel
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

```bash
# Create an admin user
curl -X POST http://localhost:8001/auth/register \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"admin123","role":"admin"}'
```

Then open **http://localhost:5173** and sign in with `admin` / `admin123`.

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
  -d "username=admin&password=admin123" | \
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

Expected: **258 passed.**

### End-to-end mission test

```bash
./test_all_missions.sh
```

Runs all four mission types against the simulator, prints a summary for each.

---

## Security Model

ZukoIntel treats governance as the primary layer, not a bolt-on.

| Concern | Implementation |
|---------|---------------|
| **Identity** | JWT with password hashing (PBKDF2-SHA256) |
| **Authentication** | `OAuth2PasswordBearer` + `get_current_user` dependency |
| **Authorization** | `require_role("admin")` style dependencies; per-tool role permissions |
| **Approval** | Every mission and every approval-required tool creates an `ApprovalRequest` row |
| **Brute-force protection** | Failed logins are rate-limited per (username, client_ip) |
| **Sandbox isolation** | Docker with `--network none`, CPU/memory/process/file limits |
| **Secrets** | `.env` (gitignored); all secrets read via `os.getenv` |
| **Audit trail** | Every mission event, sandbox execution, and approval written to PostgreSQL and `logs/audit.jsonl` |
| **Input validation** | Strict Pydantic models with length, pattern, and payload-size limits |

**What ZukoIntel does NOT do:** issue motor or actuator commands directly. Low-level control is the responsibility of the flight controller (PX4 / ArduPilot). The AI never has authority over hardware; it only proposes, and the deterministic PCS + human gate approve.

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
| 18 | Multi-system fleet deconfliction | Planned |
| 19 | Hardware-in-the-loop | Deferred (hardware) |
| 20 | First physical prototype (X500 V2 + Pixhawk 6C) | Planned |

**Software-only additions completed:**
- CLI + WebSocket + all four mission types verified end-to-end
- Automated test suite (258 tests)
- Security hardening (rate limiting, input validation, audit query)
- Multi-vehicle mission executor
- Operator dashboard with live map

---

## Status

The software platform is **functional and tested end-to-end** on a simulated vehicle. Robotics and hardware stages are deferred until access to appropriate compute and physical hardware is available.
This is not a weapons system. It is a governance and mission-management layer. Autonomous targeting and weapon engagement are explicitly out of scope.

---

## License

All rights reserved.

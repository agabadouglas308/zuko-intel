# ZukoIntel — System Architecture

This document describes the internal design of the ZukoIntel platform,
including how the major components communicate, where the trust boundaries
sit, and why each layer exists.

---

## Design Principles

1. Governance precedes capability. No action runs without identity,
   permission, risk classification, approval (when required), and audit.
2. The AI advises. The deterministic engine decides. The LLM never has
   authority over hardware or mission state.
3. Hardware is abstracted. The same mission logic drives a Python
   simulator, a MAVLink-speaking PX4 device, or a real flight controller.
4. Everything is auditable. Every mission event, approval, sandbox
   execution, and tool invocation is persisted and queryable.
5. Fail-soft, not fail-crash. External services (weather, airspace,
   solar) degrade gracefully to cached data.

---

## High-Level Layers

    +--------------------------------------------------------------+
    |  Operator Dashboard (React + Vite + Leaflet + Tailwind)      |
    |  Login, Missions, Live Events, Vehicle Map, Debrief          |
    +----------------------------+---------------------------------+
                                 | HTTPS + WebSocket
                                 v
    +--------------------------------------------------------------+
    |  FastAPI Backend                                             |
    |                                                              |
    |  +-------------+  +--------------+  +---------------------+  |
    |  | Auth + RBAC |  | Approval     |  | Audit Query         |  |
    |  | JWT + rate  |  | Workflow     |  | /audit              |  |
    |  | limiting    |  |              |  |                     |  |
    |  +-------------+  +--------------+  +---------------------+  |
    |                                                              |
    |  +----------------------------------------------------------+ |
    |  | Mission Control Engine (MCE)                             | |
    |  |  - HTN Planner (deterministic task decomposition)        | |
    |  |  - Predictive Constraint Solver (battery, geofence,      | |
    |  |    altitude, weather, airspace, daylight)                | |
    |  |  - LLM Advisor (GROQ, advisory only)                     | |
    |  |  - Fail-Safe Evaluator (RTL, land, abort)                | |
    |  |  - Fleet Allocator (scored task-to-vehicle assignment)   | |
    |  +----------------------------------------------------------+ |
    |                                                              |
    |  +-------------+  +--------------+  +---------------------+  |
    |  | Agent       |  | Sandbox      |  | Simulation          |  |
    |  | GROQ + tools|  | Docker + RBAC|  | Kinematic vehicles  |  |
    |  +-------------+  +--------------+  +---------------------+  |
    |                                                              |
    |  +----------------------------------------------------------+ |
    |  | External World Integrations                              | |
    |  |  - Geo (WGS-84 origin)                                   | |
    |  |  - Weather (Open-Meteo)                                  | |
    |  |  - Airspace (OurAirports, OpenSky, restricted zones)     | |
    |  |  - Solar (astral)                                        | |
    |  +----------------------------------------------------------+ |
    +----------------------------+---------------------------------+
                                 |
                                 v
    +--------------------------------------------------------------+
    |  PostgreSQL 16 (missions, tasks, events, approvals, audit)   |
    |  Docker (sandbox isolation)                                  |
    |  MAVLink bridge (UDP 14550+, QGC / Mission Planner / PX4)    |
    +--------------------------------------------------------------+

---

## Component Responsibilities

### 1. Authentication & Authorization
- File: backend/routes/auth.py
- JWT-based sessions. Passwords hashed with PBKDF2-SHA256.
- Roles: admin, operator, approver.
- Login rate limiter: 5 failures per (username, client_ip) -> 429 for 15 min.
- Security headers middleware adds CSP, HSTS, X-Frame-Options, and others.

### 2. Approval Workflow
- Files: backend/routes/approval.py, backend/approval_agent.py
- A request is created for any action that requires human review.
- ApprovalRequest rows carry requester_id, approver_id, action_type,
  action_details, status, and resolved_at.
- Mission launches generate a linked ApprovalRequest automatically.

### 3. Mission Control Engine (MCE)
- Files: backend/services/mce_service.py, src/mce/
- State machine: draft -> planning -> awaiting_approval -> approved ->
  executing -> completed | failed | aborted.
- Tasks are HTN-decomposed into primitives (takeoff, navigate, hover,
  land, inspect).
- The PCS validates the whole plan before approval and again every 2
  seconds in flight.
- Fail-safe evaluator overrides everything on critical thresholds.

### 4. Predictive Constraint Solver (PCS)
- File: src/mce/pcs/mission_pcs.py
- Pure functions, no I/O. Testable in isolation.
- Constraints: max altitude, geofence, battery reserve, wind,
  visibility, daylight, restricted zones, airport proximity.
- Returns valid/invalid plus violations and warnings.

### 5. LLM Advisor
- File: src/mce/llm/advisor.py
- Uses GROQ chat completions with JSON response format.
- Two roles:
  - interpret_objective: plain English -> structured mission request.
  - suggest_mitigations: violations -> proposed recovery options.
- The advisor never writes to mission state or vehicle commands.

### 6. Fleet Allocation
- File: backend/services/allocation_service.py
- Scores each task against each vehicle on proximity, battery
  feasibility, and load balance.
- Hard filters: status not failed, mission_type supported, battery
  above reserve.
- Reassignment reruns allocation on pending tasks when a vehicle fails.

### 7. Fail-Safe
- File: backend/services/failsafe_service.py
- Runs on every telemetry poll.
- Actions: rtl, land, abort.
- Emits failsafe_triggered events with action, reason, and telemetry
  snapshot.

### 8. Simulation Platform
- File: src/simulation/vehicle.py
- Kinematic quadcopter with battery drain, wind drift, cold-battery
  effects, arrival thresholds.
- Commands: takeoff, navigate, hover, land, rtl, abort, reset.
- Failure injection: gps_loss, motor_failure, baro_drift, compass_error,
  battery_drop.

### 9. Sensor Realism
- File: src/simulation/sensors.py
- Noisy GPS, drifting barometer, biased compass.
- Low-pass filter produces an estimated state.
- estimation_error_m exposes the Sim2Real gap.

### 10. Governed Sandbox
- Files: backend/services/sandbox_service.py, src/sandbox/
- Docker execution with --network none, CPU/memory/pids/file limits.
- Token-bucket rate limiting and semaphore concurrency control.
- Every execution persisted to sandbox_executions.

### 11. Agent
- File: src/agent/agent.py
- Interprets user prompts into tool calls using GROQ.
- Tool registry with per-role permissions (ToolPermission table).
- All tool execution is routed through the sandbox.

### 12. External World Integrations
- Geo: backend/services/geo_service.py (WGS-84 origin, haversine)
- Weather: backend/services/weather_service.py (Open-Meteo, 30 min cache)
- Airspace: backend/services/airspace_service.py (OurAirports CSV cache,
  OpenSky live aircraft, restricted zones JSON)
- Solar: backend/services/solar_service.py (astral library)

### 13. MAVLink Bridge
- File: src/mavlink/bridge.py
- Wraps a VehicleSimulator and speaks MAVLink over UDP.
- Outbound: HEARTBEAT, SYS_STATUS, GPS_RAW_INT, GLOBAL_POSITION_INT,
  ATTITUDE, BATTERY_STATUS, VFR_HUD.
- Inbound: COMMAND_LONG (ARM/TAKEOFF/LAND/RTL),
  SET_POSITION_TARGET_LOCAL_NED, PARAM_REQUEST_LIST.
- One bridge per vehicle, ports assigned from 14550 upward.

### 14. Persistence
- Files: backend/models.py, backend/database.py
- PostgreSQL 16 in Docker. SQLAlchemy 2.0 ORM.
- Alembic manages schema migrations.
- In-flight vehicles are marked paused on backend restart.
- Orphaned missions are failed cleanly on startup.

### 15. Capability & Effectors
- Files: src/capability/
- CapabilityProfile declares mobility, sensors, actuators, and effectors
  per vehicle. EffectorProfile adds category, lethality class, minimum
  authorization tier, range, and immutable prohibitions.
- The PCS validates every effector task against the profile before a plan
  can be approved. Kinetic intercept appears in no default profile.

### 16. Perception
- Files: src/perception/, backend/services/perception_service.py
- Pipeline: source -> detector -> projector -> emitter.
- Sources: synthetic, video file, webcam.
- Detectors: null, motion, Haar, HOG, YOLO (COCO), custom drone model.
- Emitters: HTTP, JSONL, in-process callable.
- Pinhole pixel-to-local-NED projection; events land in /perception/events.

### 17. Digital ROE
- Files: backend/services/reaction_policy_service.py,
  backend/routes/reaction_policy.py
- Maps a threat level to a response tier (0 observe ... 6 kinetic ...
  7 disengage) and the authority that tier requires.
- Policies clamp escalation with max_authorized_tier and can declare
  immutable prohibitions; kinetic is prohibited in all shipped templates.
- Pure and deterministic: it proposes a release, it never executes one.

### 18. Decision Audit
- Files: backend/services/decision_audit_service.py, src/tracks/
- Chains link a perception event to the understanding result, the
  proposed action, its authorization, and the final outcome.
- Chains are closed on every terminal path (completed, failed, aborted).

### 19. Fleet
- Files: src/fleet/deconfliction.py, src/fleet/swarm_policy.py,
  backend/services/allocation_service.py
- Deconfliction detects spatial and temporal conflicts between
  concurrent vehicle plans with a sweep over task windows.
- Swarm policy covers leader handoff and relay reassignment.

---

## Data Flow: A Single Mission

1. Operator submits a mission via the dashboard.
2. Backend calls the LLM advisor to interpret the objective.
3. HTN planner decomposes into a task graph.
4. Airspace, weather, and solar services are queried.
5. PCS validates the plan against all constraints.
6. Mission policy service classifies risk (low / medium / high).
7. ApprovalRequest is created if risk requires it.
8. Operator approves -> state flips to approved.
9. MCE allocates tasks across the fleet.
10. MCE dispatches commands to each vehicle.
11. Each vehicle's MAVLink bridge streams telemetry at 2 Hz.
12. Position samples are recorded every 3 seconds for the debrief.
13. PCS re-validates every 2 seconds against live telemetry.
14. Fail-safe evaluator runs on every telemetry poll.
15. On completion, the mission is marked completed and events are
    available for replay.

---

## Trust Boundaries

- Client-to-backend: JWT + HTTPS (or localhost HTTP in dev).
- Backend-to-database: local Postgres over TCP.
- Backend-to-sandbox: Docker API, sandbox has no network.
- Backend-to-vehicle: HTTP REST (simulator) or MAVLink UDP.
- Backend-to-external-APIs: read-only HTTP with fallback caches.

The LLM is on the advisory side of the trust boundary. It cannot write
to mission state, vehicle commands, or approval records.

---

## What Is Not in This Architecture

- No ROS 2 native integration yet (deferred pending hardware).
- No PX4 SITL yet (deferred pending hardware).
- No physical hardware integration yet (deferred pending funding).

Perception, capability profiles, fleet deconfliction, and the
rules-of-engagement ladder are implemented in software (Components 15-19
below); they run against the simulator until hardware is available.

---

## Directory Reference

    backend/             FastAPI app and services
      main.py            App entry, lifespan, middleware
      config.py          Settings loaded from .env
      database.py        SQLAlchemy engine + session
      models.py          All ORM models
      approval_agent.py  ApprovalService
      middleware/        Security headers
      routes/            HTTP and WebSocket endpoints
      services/          MCE, sandbox, allocation, failsafe, weather,
                         airspace, solar, recovery, rate limiting,
                         simulation, MAVLink

    src/                 Core mission logic (imported by backend)
      mce/               Mission Control Engine
        core/            Mission, Waypoint, StateMachine
        htn/             HTN planner
        pcs/             Predictive Constraint Solver
        llm/             LLM advisor
        cli/             zukoctl CLI
      agent/             Agent runtime
      sandbox/           Sandbox manager and config
      simulation/        VehicleSimulator, SensorSuite, EKF
      mavlink/           MAVLink bridge and conversions
      governance/        AuditLogger, Authorizer
      capability/        CapabilityProfile, EffectorProfile, presets
      perception/        sources, detectors, projector, emitters
      fleet/             DeconflictionEngine, SwarmPolicyEngine
      tracks/            Track lifecycle
      compliance/        Deployment compliance claims
      tenancy/ sso/ c2/  Tenant context, SSO, C2 ingest

    frontend/            React dashboard
      src/               React source
        api.ts           Axios with auth interceptors
        auth.tsx         Auth context
        App.tsx          Router
        components/      Layout and shared UI
        pages/           Dashboard, Missions, MissionDetail,
                         MissionNew, MissionDebrief, Vehicles, Login

    tests/               pytest suite (588 tests)
    alembic/             Database migrations
    scripts/             migrate, new_migration, downgrade
    docs/                Screenshots and demo assets
    .github/workflows/   CI pipeline

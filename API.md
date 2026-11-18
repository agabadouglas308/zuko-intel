# ZukoIntel — API Reference

Base URL: http://localhost:8001
OpenAPI docs: http://localhost:8001/docs

All endpoints (except /auth/login, /auth/register, /health) require a
Bearer token in the Authorization header:

    Authorization: Bearer <jwt>

Tokens are obtained from /auth/login. The default lifetime is 480
minutes (8 hours); set ACCESS_TOKEN_EXPIRE_MINUTES (30 is recommended
for production deployments).

---

## Authentication

### POST /auth/register
Create a new user. Password must be at least 8 characters and contain
an uppercase letter, a lowercase letter, and a digit.

Request body:

    {
      "username": "operator1",
      "password": "Str0ngPass",
      "role": "operator"
    }

Response: 200 OK

    {
      "username": "operator1",
      "role": "operator",
      "is_active": true
    }

Errors:
- 400 if the username exists or the password fails policy.

### POST /auth/login
Exchange credentials for a JWT. Form-encoded body.

Request:

    curl -X POST http://localhost:8001/auth/login \
      -H "Content-Type: application/x-www-form-urlencoded" \
      -d "username=admin&password=admin123"

Response: 200 OK

    {
      "access_token": "eyJ...",
      "token_type": "bearer"
    }

Errors:
- 401 on wrong credentials.
- 429 if the login rate limiter has locked the account
  (5 failures per username + IP within 5 minutes -> 15-minute lockout).

### GET /auth/me
Return the current user.

Response: 200 OK

    {
      "username": "admin",
      "role": "admin",
      "is_active": true
    }

### POST /auth/ws-ticket
Issue a short-lived, single-use ticket for WebSocket authentication.

Response: 200 OK

    {
      "ticket": "fS-6HvAwES7SVPC43isLaHSKqdWjaEBm",
      "expires_in": 30
    }

Use the ticket in the WebSocket URL:

    ws://localhost:8001/missions/{id}/ws?ticket=<ticket>

---

## Missions

### POST /missions
Create a mission.

Request body:

    {
      "name": "Inspect Tower",
      "objective": "Inspect a point 30 meters north at 10m altitude",
      "mission_type": "inspect",
      "parameters": {
        "target": {"x": 0, "y": 30, "z": 0},
        "cruise_alt": 20
      },
      "vehicle_ids": ["<vid>"],
      "constraints": {
        "max_altitude": 120,
        "geofence": {"min_x": -500, "max_x": 500,
                     "min_y": -500, "max_y": 500}
      },
      "use_llm": true
    }

Fields:
- mission_type is optional. If omitted and use_llm=true, the LLM
  advisor infers it.
- vehicle_ids is optional. If omitted, the first available vehicle is
  used.
- constraints is optional. Defaults to a 500m square geofence.

Response: 200 OK

    {
      "id": "uuid",
      "name": "Inspect Tower",
      "state": "awaiting_approval",
      "mission_type": "inspect",
      "objective": "...",
      "assigned_vehicles": ["<vid>"],
      "created_at": "2026-01-15T12:00:00",
      "policy": {
        "requires_approval": true,
        "risk_level": "medium",
        "reasons": ["Standard operational mission"],
        "approver_roles": ["admin", "approver"],
        "estimated_duration_s": 45.2,
        "task_count": 6,
        "area_span_m": 30.0
      },
      "approval_request_id": "uuid"
    }

### GET /missions
List recent missions.

Response: 200 OK

    [
      {"id": "uuid", "name": "...", "state": "completed",
       "mission_type": "inspect", "created_at": "..."},
      ...
    ]

### GET /missions/{id}
Return full details for one mission, including plan, constraints,
events, and error_message.

### GET /missions/{id}/events
Return the ordered event stream.

    [
      {
        "timestamp": "2026-01-15T12:00:01",
        "event_type": "task_start",
        "actor": "system",
        "details": {"task_type": "takeoff", "vehicle_id": "<vid>"}
      },
      ...
    ]

Event types:
- plan_validated
- policy_evaluated
- approval_requested
- mission_start
- task_start / task_end
- position_sample
- failsafe_triggered
- constraint_violation
- llm_advice
- mission_completed / mission_failed / mission_aborted
- fleet_allocated / fleet_reallocated
- mission_recovered_as_failed

### POST /missions/{id}/approve
Approve a mission awaiting approval. Also resolves the linked
ApprovalRequest.

Response: 200 OK

    {"ok": true, "state": "approved",
     "approval_request_id": "uuid"}

### POST /missions/{id}/deny
Deny a mission awaiting approval.

Request body:

    {"reason": "Weather too rough"}

Response: 200 OK

    {"ok": true, "state": "aborted"}

### POST /missions/{id}/execute-with-token
Start executing an approved mission. The body must contain the caller's
JWT so the MCE can forward it to the simulator API.

Request body:

    {"token": "eyJ..."}

Response: 200 OK

    {"ok": true, "message": "Mission execution started"}

### POST /missions/{id}/pause
### POST /missions/{id}/resume
### POST /missions/{id}/abort

Pause, resume, or abort a running mission.

Abort is a terminal transition. It also sends an abort command to all
assigned vehicles.

Response: 200 OK

    {"ok": true, "state": "aborted",
     "previous_state": "executing"}

### GET /missions/{id}/replay
Return the full event stream, ordered position track, and summary for
the debrief view.

    {
      "mission": {...},
      "events": [...],
      "track": [
        {"timestamp": "...", "lat": 51.5, "lng": -0.12,
         "x": 12.3, "y": 4.5, "z": 20, "battery": 92, "status": "flying",
         "vehicle_id": "<vid>"},
        ...
      ],
      "summary": {
        "duration_s": 45.2,
        "distance_m": 380.4,
        "max_altitude_m": 20.0,
        "min_battery_pct": 94.3,
        "sample_count": 15,
        "task_count": 6,
        "completed_tasks": 6,
        "final_state": "completed",
        "event_count": 25
      }
    }

### GET /missions/{id}/allocation
Show which vehicle is executing which tasks. Includes reassignment
history.

    {
      "mission_id": "uuid",
      "assigned_vehicles": ["<vid>"],
      "groups": {
        "<vid>": [
          {"task_id": "uuid", "task_type": "takeoff",
           "order_index": 0, "state": "completed", "parameters": {}}
        ]
      },
      "reassignments": [...]
    }

---

## Simulation

### POST /sim/vehicles
Create a simulated vehicle and attach a MAVLink bridge.

Request body:

    {"name": "alpha-1", "home_x": 0, "home_y": 0, "home_z": 0}

Response: 200 OK

    {
      "vehicle_id": "b88d4b38",
      "name": "alpha-1",
      "status": "idle",
      "created_by": "admin",
      "mavlink": {
        "udp_port": 14550,
        "connection_string": "udpin:127.0.0.1:14550",
        "system_id": 1,
        "component_id": 1,
        "running": true,
        "armed": false,
        "origin": {"lat": 51.5074, "lng": -0.1278, "alt_msl": 0.0}
      }
    }

### GET /sim/vehicles
List vehicle IDs.

    {"vehicles": ["b88d4b38", "ea1cb0ba"]}

### GET /sim/vehicles/{id}/telemetry
Return current telemetry. Includes true_position (ground truth),
position (estimated / sensor-fused), global (lat/lng/alt_msl),
and estimation_error_m.

### POST /sim/vehicles/{id}/command
Send a command.

Request body:

    {"command": "navigate",
     "parameters": {"x": 100, "y": 50, "z": 20}}

Commands:
- takeoff {altitude}
- navigate {x, y, z}
- hover {}
- land {}
- rtl {}
- abort {}
- reset {}

### POST /sim/vehicles/{id}/failure
Inject a failure.

Request body:

    {"mode": "gps_loss", "enable": true}

Modes:
- gps_loss
- motor_failure
- baro_loss / baro_drift
- compass_loss / compass_error
- battery_drop (drops to 8% for fail-safe testing)

### GET /sim/vehicles/{id}/sensors
Return raw sensor readings, estimated state, and true position.

### DELETE /sim/vehicles/{id}
Delete a vehicle and detach its MAVLink bridge.

### GET /sim/vehicles/{id}/ws
WebSocket. Streams telemetry at 2 Hz. Requires ?ticket=<one-time-ticket>.

### GET /sim/weather
Return current weather at the sim origin.

    {
      "temperature_c": 12.4,
      "humidity_pct": 78,
      "wind_speed_mps": 4.2,
      "wind_direction_deg": 220,
      "wind_north_mps": 2.7,
      "wind_east_mps": 3.2,
      "visibility_m": 15000,
      "source": "open-meteo",
      "fetched_at": 1726900000.0
    }

### GET /sim/airspace
Return airports, live aircraft, and restricted zones near the origin.

### GET /sim/solar
Return current sun state at the sim origin.

### GET /sim/config
Return simulation config (origin, etc).

### POST /sim/origin
Change the geographic origin at runtime. Admin or approver only.

Request body:

    {"lat": 40.7128, "lng": -74.0060, "alt_msl": 10.0}

---

## Sandbox

### POST /sandbox/execute
Execute code in a governed Docker sandbox.

Request body:

    {
      "tool_name": "greet",
      "parameters": {"name": "John"},
      "code": "print('Hello')",
      "language": "python"
    }

Response: 200 OK

    {
      "status": "completed",
      "execution_id": "c1adf467",
      "stdout": "Hello\n",
      "stderr": "",
      "exit_code": 0
    }

Enforced limits:
- CPU: 0.5 cores
- Memory: 256 MB
- Timeout: 30 s
- Network: disabled

---

## Agent

### POST /agent/ask
Interpret a natural-language request and invoke a tool.

Request body:

    {"prompt": "Greet John", "wait_for_approval": true}

Response: the tool result (stdout, stderr, exit_code).

### POST /tool/discover
Register a new tool.

### GET /tools
List registered tools.

### DELETE /tool/{name}
Delete a tool. Admin or approver only.

---

## Approval

### POST /approval/request
Create a generic approval request.

### GET /approval/pending
List pending requests (approver or admin only).

### POST /approval/{request_id}/approve
### POST /approval/{request_id}/deny

### GET /approval/{request_id}
Get the status of a request.

---

## Audit

### GET /audit
Query the audit log. Admin or approver only.

Query parameters:
- action: filter by action name
- mission_id: filter by mission
- user_id: filter by user
- since_minutes: default 60, max 43200 (30 days)
- limit: default 100, max 1000
- offset: default 0
- format: json (default) or csv

Response (JSON):

    {
      "items": [
        {"timestamp": "...", "action": "MISSION_CREATED",
         "mission_id": "uuid", "user_id": "admin", "details": {...}}
      ],
      "pagination": {
        "total": 245,
        "limit": 100,
        "offset": 0,
        "has_more": true
      }
    }

Response (CSV): a downloadable file with headers
timestamp,action,mission_id,user_id,details.

---

## Health

### GET /health
Returns backend status, version, and DB connectivity.

    {"status": "ok", "version": "0.1.0", "database": "connected"}

---

## Error Responses

FastAPI returns errors in a standard envelope:

    {"detail": "Error message here"}

Common status codes:
- 400: bad request (validation, business rule)
- 401: missing or invalid token
- 403: insufficient role
- 404: resource not found
- 422: Pydantic validation error (field-level detail)
- 429: rate limit exceeded (Retry-After header set)
- 500: unexpected server error

---

## Rate Limiting

Per-user, per-category token buckets:

| Category  | Limit        | Applies to                    |
|-----------|--------------|-------------------------------|
| missions  | 600 / minute | /missions, /mission           |
| sim       | 600 / minute | /sim                          |
| sandbox   | 60 / minute  | /sandbox                      |
| agent     | 30 / minute  | /agent, /tool                 |
| default   | 600 / minute | everything else authenticated |

/auth, /health, /docs, /openapi, /audit are exempt from the general
limiter. Login is separately limited (5 failures -> 15-min lockout).

On 429, the Retry-After header specifies how many seconds to wait.

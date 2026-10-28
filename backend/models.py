from datetime import datetime
import uuid
from sqlalchemy import Column, String, Integer, Float, JSON, DateTime, Enum, Text, Enum as SQLEnum, UniqueConstraint
from sqlalchemy.sql import func
import enum

from backend.database import Base
from src.util.time import utcnow

class Tenant(Base):
    """
    A sovereign customer deployment. Every user and every scoped
    resource (mission, perception event, track, fleet, policy) belongs
    to exactly one tenant.

    One ZukoIntel install can host multiple tenants; queries are scoped
    so a user in tenant A never sees tenant B's data.
    """
    __tablename__ = "tenants"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    code = Column(String(16), unique=True, nullable=False, index=True)   # "ug", "ke"
    display_name = Column(String(128), nullable=False)
    status = Column(String(32), nullable=False, default="active", index=True)
    # Optional link to a nation pack, if the tenant was provisioned from one.
    nation_pack_id = Column(String(64), nullable=True)
    # Free-form
    tenant_metadata = Column("metadata", JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class SSOConfig(Base):
    """
    One OIDC integration for one tenant.

    A ministry's IT team creates this via the admin API, then their
    staff authenticate at their own IdP. ZukoIntel receives the OIDC
    authorization code, exchanges it for tokens, verifies the ID
    token, and issues a ZukoIntel JWT.

    NOTE: client_secret is stored plaintext. For a defence deployment
    this should be encrypted at rest (Phase 12.5 hardening adds a
    KEK-backed envelope). For now, store on a filesystem with strict
    permissions.
    """
    __tablename__ = "sso_configs"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id = Column(String(36), nullable=False, index=True)
    display_name = Column(String(128), nullable=False)
    # OIDC issuer URL. Discovery doc is fetched from
    # <issuer>/.well-known/openid-configuration
    issuer = Column(String(255), nullable=False, unique=True, index=True)
    client_id = Column(String(255), nullable=False)
    # Encrypted at rest via backend.services.crypto. Storage format
    # is versioned; see that module for details.
    client_secret = Column(Text, nullable=False)
    # Where the IdP should redirect after auth. Must match the
    # IdP's allow-list exactly.
    redirect_uri = Column(String(255), nullable=False)
    # Emails ending in this domain resolve to this SSO config.
    # e.g. "mod.gov.ug" -> ug tenant, Azure AD.
    email_domain = Column(String(128), nullable=False, index=True)
    # Role assigned to auto-provisioned users. Overridable by
    # role_mapping below.
    default_role = Column(String(50), default="operator")
    # JSON map of IdP group name -> ZukoIntel role.
    # e.g. {"Zuko-Admins": "admin", "Zuko-Approvers": "approver"}
    role_mapping = Column(JSON, nullable=True)
    # If 0, only previously-provisioned users may log in.
    auto_provision = Column(Integer, default=1)
    active = Column(Integer, default=1, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class MissionStatus(str, enum.Enum):
    PLANNING = "planning"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    EXECUTING = "executing"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    ABORTED = "aborted"

class Mission(Base):
    __tablename__ = "missions"

    id = Column(String(8), primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    waypoints = Column(JSON, nullable=False)
    battery_capacity = Column(Float, nullable=False)
    max_altitude = Column(Float, nullable=False)
    status = Column(Enum(MissionStatus), default=MissionStatus.PLANNING)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)
    error_message = Column(Text, nullable=True)

class SandboxExecution(Base):
    __tablename__ = "sandbox_executions"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String(255), nullable=False, index=True)
    tool_name = Column(String(255), nullable=False, index=True)
    parameters = Column(JSON, nullable=False)          # JSON object
    result = Column(JSON, nullable=True)               # JSON result
    status = Column(String(50), nullable=False, default="pending", index=True)
    error_message = Column(Text, nullable=True)
    started_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)
    execution_time_ms = Column(Integer, nullable=True)

class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(DateTime(timezone=True), server_default=func.now())
    action = Column(String(255), nullable=False)
    mission_id = Column(String(8), nullable=True)
    details = Column(JSON, nullable=True)
    user_id = Column(String(255), nullable=True)
    prev_hash = Column(String(64), nullable=True)
    entry_hash = Column(String(64), nullable=True, index=True)

class User(Base):
    __tablename__ = "users"

    id = Column(String(255), primary_key=True)
    username = Column(String(255), unique=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    role = Column(String(50), default="operator")
    is_active = Column(Integer, default=1)
    # Tenant scoping. Nullable to allow the migration to backfill
    # existing users before the enforcement layer turns on.
    tenant_id = Column(String(36), nullable=True, index=True)
    # Phase 12.4 — national identity.
    # auth_source: "local" (password) or "sso" (OIDC)
    auth_source = Column(String(16), default="local", nullable=False, index=True)
    # For SSO users, the pair (issuer, subject) uniquely identifies
    # them at the IdP. Both indexed so login lookup is O(1).
    sso_subject = Column(String(255), nullable=True, index=True)
    sso_issuer = Column(String(255), nullable=True, index=True)

    # MFA
    mfa_secret = Column(Text, nullable=True)  # Encrypted via SecretsCipher
    mfa_enabled = Column(Integer, default=0, nullable=False)

class Tool(Base):
    __tablename__ = "tools"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), unique=True, nullable=False)
    description = Column(Text, nullable=False)
    parameters_schema = Column(JSON, nullable=True)
    language = Column(String(50), default="python")
    code_template = Column(Text, nullable=True)
    is_active = Column(Integer, default=1)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

class ToolPermission(Base):
    __tablename__ = "tool_permissions"

    id = Column(Integer, primary_key=True, index=True)
    tool_id = Column(Integer, nullable=False, index=True)
    role = Column(String(50), nullable=False)
    allowed = Column(Integer, default=1)
    requires_approval = Column(Integer, default=0)

class ApprovalStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    EXPIRED = "expired"

class ApprovalRequest(Base):
    __tablename__ = "approval_requests"

    id = Column(Integer, primary_key=True, index=True)
    request_id = Column(String(36), unique=True, nullable=False, default=lambda: str(uuid.uuid4()))
    requester_id = Column(String(255), nullable=False, index=True)
    approver_id = Column(String(255), nullable=True)
    action_type = Column(String(50), nullable=False)  # "tool_execution", "mission_launch", "sandbox_exec"
    action_details = Column(JSON, nullable=False)
    status = Column(Enum(ApprovalStatus), default=ApprovalStatus.PENDING)
    # Multi-signature workflow. Defaults keep the historical single-signature
    # behaviour for existing requests and non-reactive actions.
    required_signatures = Column(Integer, nullable=False, server_default="1", default=1)
    required_roles = Column(JSON, nullable=True)   # e.g. ["commander"] or ["approver"]
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    reason = Column(Text, nullable=True)  # Reason for denial or notes


class ApprovalSignature(Base):
    """One person's decision on an approval request.

    Separate rows (rather than a counter) give distinct-user enforcement,
    per-signer audit, and the ability to show who is still required.
    """
    __tablename__ = "approval_signatures"

    id = Column(Integer, primary_key=True, index=True)
    request_id = Column(String(36), nullable=False, index=True)
    user_id = Column(String(255), nullable=False, index=True)
    role = Column(String(50), nullable=False)
    decision = Column(String(20), nullable=False)   # "approve" | "deny"
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("request_id", "user_id", name="uq_approval_sig_user"),
    )


class EffectorRelease(Base):
    """A single, explicitly authorized effector release (dry-run by default).

    The release is a separate governed action from the mission: the mission
    approval authorizes the sortie, this row authorizes the effect. It carries
    its own commander approval and never inherits consent from the mission.
    """
    __tablename__ = "effector_releases"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    mission_id = Column(String(36), nullable=False, index=True)
    effector_id = Column(String(64), nullable=False)
    target = Column(JSON, nullable=False)
    duration_s = Column(Float, nullable=False, default=0.0)
    # pending_approval -> approved -> active -> completed | aborted | denied
    state = Column(String(24), nullable=False, default="pending_approval", index=True)
    requested_by = Column(String(255), nullable=False)
    authorized_by = Column(String(255), nullable=True)
    approval_request_id = Column(String(36), nullable=True, index=True)
    simulated = Column(Integer, nullable=False, default=1)
    detail = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    started_at = Column(DateTime(timezone=True), nullable=True)
    ended_at = Column(DateTime(timezone=True), nullable=True)


class Vehicle(Base):
    __tablename__ = "vehicles"

    id = Column(String(36), primary_key=True)
    name = Column(String(255), nullable=False, index=True)
    model = Column(String(100), default="sim_quadcopter")
    status = Column(String(50), default="idle", index=True)

    # Home position
    home_x = Column(Float, default=0.0)
    home_y = Column(Float, default=0.0)
    home_z = Column(Float, default=0.0)

    # Live state
    pos_x = Column(Float, default=0.0)
    pos_y = Column(Float, default=0.0)
    pos_z = Column(Float, default=0.0)
    vel_x = Column(Float, default=0.0)
    vel_y = Column(Float, default=0.0)
    vel_z = Column(Float, default=0.0)
    heading = Column(Float, default=0.0)
    battery = Column(Float, default=100.0)
    gps_ok = Column(Integer, default=1)
    motor_ok = Column(Integer, default=1)

    # Current target (null when idle/hovering)
    target_x = Column(Float, nullable=True)
    target_y = Column(Float, nullable=True)
    target_z = Column(Float, nullable=True)

    # Fleet capabilities. Structure:
    #   {
    #     "mission_types": ["inspect", "patrol"],
    #     "max_flight_time_s": 1200,
    #     "max_payload_kg": 0.5,
    #     "battery_capacity_wh": 100.0
    #   }
    capabilities = Column(JSON, nullable=True)

    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class VehicleTelemetry(Base):
    __tablename__ = "vehicle_telemetry"

    id = Column(Integer, primary_key=True, index=True)
    vehicle_id = Column(String(36), nullable=False, index=True)
    timestamp = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    pos_x = Column(Float)
    pos_y = Column(Float)
    pos_z = Column(Float)
    vel_x = Column(Float)
    vel_y = Column(Float)
    vel_z = Column(Float)
    heading = Column(Float)
    battery = Column(Float)
    status = Column(String(50))
    gps_ok = Column(Integer, default=1)
    motor_ok = Column(Integer, default=1)


class MissionType(str, enum.Enum):
    INSPECT = "inspect"
    PATROL = "patrol"
    SEARCH = "search"
    DELIVER = "deliver"
    PERIMETER = "perimeter"
    GRID_SCAN = "grid_scan"
    WAYPOINT_LIST = "waypoint_list"
    SURVEY = "survey"
    RESPONSE = "response"
    CUSTOM = "custom"


class MissionState(str, enum.Enum):
    DRAFT = "draft"
    PLANNING = "planning"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    EXECUTING = "executing"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    ABORTED = "aborted"


class TaskState(str, enum.Enum):
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class MissionV2(Base):
    __tablename__ = "missions_v2"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(255), nullable=False)
    mission_type = Column(SQLEnum(MissionType), nullable=False, default=MissionType.CUSTOM)
    objective = Column(Text, nullable=False)                # natural language
    state = Column(SQLEnum(MissionState), nullable=False, default=MissionState.DRAFT, index=True)
    plan = Column(JSON, nullable=True)                      # full task graph as JSON
    constraints = Column(JSON, nullable=True)               # geofence, battery reserve, max_alt
    # Vehicle assignment: single now, list-ready for future multi-vehicle
    assigned_vehicles = Column(JSON, nullable=False, default=list)   # ["vehicle_id"]
    created_by = Column(String(255), nullable=False)
    approved_by = Column(String(255), nullable=True)
    # Phase 12.2b — tenant scoping.
    tenant_id = Column(String(36), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    last_heartbeat = Column(DateTime(timezone=True), nullable=True, index=True)
    error_message = Column(Text, nullable=True)


class MissionTaskV2(Base):
    __tablename__ = "mission_tasks_v2"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    mission_id = Column(String(36), nullable=False, index=True)
    order_index = Column(Integer, nullable=False)
    task_type = Column(String(50), nullable=False)          # takeoff, navigate, hover, land, inspect
    parameters = Column(JSON, nullable=False)               # task-specific args
    state = Column(SQLEnum(TaskState), nullable=False, default=TaskState.PENDING, index=True)
    depends_on = Column(JSON, nullable=False, default=list) # list of task ids
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    result = Column(JSON, nullable=True)
    error_message = Column(Text, nullable=True)


class MissionEventV2(Base):
    __tablename__ = "mission_events_v2"

    id = Column(Integer, primary_key=True, index=True)
    mission_id = Column(String(36), nullable=False, index=True)
    timestamp = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    event_type = Column(String(50), nullable=False)         # state_change, task_start, task_end, llm_advice, constraint_violation, etc.
    actor = Column(String(255), nullable=True)              # user_id, "system", "llm"
    details = Column(JSON, nullable=True)

class PerceptionEvent(Base):
    """A single detection event from any sensor.

    This is the origin of the response audit chain. Every governed response
    will trace back to one or more PerceptionEvents.
    """
    __tablename__ = "perception_events"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    timestamp = Column(DateTime(timezone=True), server_default=func.now(), index=True)

    # Sensor identity
    sensor_id = Column(String(64), nullable=False, index=True)
    sensor_type = Column(String(32), nullable=False)   # camera, thermal, lidar, acoustic, radar, rf

    # Detection
    object_class = Column(String(64), nullable=False, index=True)  # person, vehicle, drone, unknown
    confidence = Column(Float, nullable=False)                     # 0.0 to 1.0

    # Position (local NED-style; x=east, y=north, z=up AGL)
    local_x = Column(Float, nullable=True)
    local_y = Column(Float, nullable=True)
    local_z = Column(Float, nullable=True)

    # Position (global WGS-84)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)
    alt_msl = Column(Float, nullable=True)

    # Motion
    heading_deg = Column(Float, nullable=True)
    speed_mps = Column(Float, nullable=True)

    # Lifecycle: new, tracking, lost, resolved, dismissed, escalated
    status = Column(String(32), nullable=False, default="new", index=True)

    # Threat classification (Phase 2 fills these in)
    threat_level = Column(String(32), nullable=True)   # unknown, benign, suspicious, hostile
    threat_score = Column(Float, nullable=True)        # 0.0 to 1.0

    # Freeform metadata (bounding box, raw classifier output, snapshot URL)
    details = Column(JSON, nullable=True)

    # Correlations
    mission_id = Column(String(36), nullable=True, index=True)
    vehicle_id = Column(String(36), nullable=True)

    # Audit
    created_by = Column(String(255), nullable=True)

class DecisionRecord(Base):
    """A single node in a decision chain.

    Every consequential action the platform takes produces a series of
    nodes sharing the same decision_id. Reading them in sequence gives
    the full reasoning chain: perception -> assessment -> policy ->
    plan -> pcs -> approval -> execution -> outcome.

    This is the source of truth for the question a defence customer,
    a regulator, or a court will ask: "Why did this happen?"
    """
    __tablename__ = "decision_records"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))

    # Chain identity
    decision_id = Column(String(36), nullable=False, index=True)
    sequence = Column(Integer, nullable=False)

    # Correlation
    mission_id = Column(String(36), nullable=True, index=True)
    perception_event_id = Column(String(36), nullable=True, index=True)

    # Node metadata
    node_type = Column(String(50), nullable=False, index=True)
    timestamp = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    actor = Column(String(255), nullable=True)

    # Content
    summary = Column(Text, nullable=True)
    payload = Column(JSON, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

class PolicyTemplate(Base):
    """A named Digital ROE policy — the identity, not the content.

    The content lives in PolicyVersion rows. Reading the current policy
    means reading the latest version. The full change history is
    preserved so a policy at the time of an incident is always
    recoverable.
    """
    __tablename__ = "policy_templates"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(64), unique=True, nullable=False, index=True)
    display_name = Column(String(128), nullable=False)
    description = Column(Text, nullable=True)
    active = Column(Integer, default=1)
    current_version = Column(Integer, default=1, nullable=False)

    created_by = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class PolicyVersion(Base):
    """A single version of a policy. Immutable once created."""
    __tablename__ = "policy_versions"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    policy_id = Column(String(36), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    config = Column(JSON, nullable=False)
    reason = Column(Text, nullable=True)
    created_by = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


# ---------------------------------------------------------------------------
# Fleets (Phase 8 — persisted so they survive backend restarts)
# ---------------------------------------------------------------------------

class FleetModel(Base):
    """
    A fleet is a named group of vehicles with roles. Members are stored
    as a JSON list on this row — fleets are small (a handful of members),
    so a join table adds complexity without benefit.
    """
    __tablename__ = "fleets"

    id = Column(String(36), primary_key=True)
    name = Column(String(120), nullable=False)
    parent_fleet_id = Column(String(36), nullable=True, index=True)
    # members is a list of {"vehicle_id": "...", "role": "...", "metadata": {...}}
    members = Column(JSON, nullable=False, default=list)
    # Free-form metadata (notes, scenario name, etc.)
    fleet_metadata = Column("metadata", JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class FleetEventModel(Base):
    """
    Persisted swarm policy events. Append-only.

    Unlike the mission event log (which is keyed to a mission), fleet
    events are keyed to a fleet and span missions. Kept for forensic
    review: "show me every leader handoff this fleet has ever had."
    """
    __tablename__ = "fleet_events"

    id = Column(String(36), primary_key=True)
    fleet_id = Column(String(36), nullable=False, index=True)
    ts = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    kind = Column(String(40), nullable=False, index=True)
    vehicle_id = Column(String(64), nullable=False)
    reason = Column(Text, nullable=True)
    details = Column(JSON, nullable=True)
    actor = Column(String(40), nullable=False, default="swarm_policy")


# ---------------------------------------------------------------------------
# Tracks (Phase 9 — persistent object tracking)
# ---------------------------------------------------------------------------

class TrackModel(Base):
    """
    A persistent object being tracked across multiple detections.

    event_ids and sensor_ids are stored as JSON lists. Tracks are small
    and their contributing-event lists are bounded (last N events), so
    a join table would add complexity without benefit.
    """
    __tablename__ = "tracks"

    id = Column(String(36), primary_key=True)
    object_class = Column(String(64), nullable=False, index=True)
    status = Column(String(32), nullable=False, index=True)

    first_seen = Column(DateTime(timezone=True), server_default=func.now())
    last_seen = Column(DateTime(timezone=True), index=True)
    update_count = Column(Integer, default=0)

    threat_level = Column(String(32), nullable=True)
    threat_score = Column(Float, default=0.0)

    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)
    alt_msl = Column(Float, nullable=True)
    local_x = Column(Float, nullable=True)
    local_y = Column(Float, nullable=True)
    local_z = Column(Float, nullable=True)
    heading_deg = Column(Float, nullable=True)
    speed_mps = Column(Float, nullable=True)

    confidence = Column(Float, default=0.0)

    event_ids = Column(JSON, default=list)
    sensor_ids = Column(JSON, default=list)
    mission_id = Column(String(36), nullable=True, index=True)
    decision_id = Column(String(36), nullable=True, index=True)

    rank_score = Column(Float, default=0.0)
    rank_reasons = Column(JSON, default=list)

    track_metadata = Column("metadata", JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class RateLimitState(Base):
    """
    Persistent rate-limiter state.

    One row per (kind, key). The `data` JSON payload is opaque to the
    DB — its shape is interpreted by the limiter class for `kind`.

    kinds:
        "login_lockout"     — key = "username:client_ip"
                              data = {"failures": [...], "locked_until": ts|null}
        "endpoint_bucket"   — key = "username|category"
                              data = {"tokens": float, "last_refill": ts}

    `expires_at` lets a cleanup pass prune stale rows. Readers ignore
    the field; writers bump it forward on each state change.
    """
    __tablename__ = "rate_limit_state"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    kind = Column(String(32), nullable=False, index=True)
    key = Column(String(255), nullable=False, index=True)
    data = Column(JSON, nullable=False, default=dict)
    expires_at = Column(DateTime(timezone=True), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("kind", "key", name="uq_rate_limit_kind_key"),
    )

class RevokedToken(Base):
    """
    Tracks JWTs that have been explicitly revoked (e.g., via /auth/logout).
    Entries can be safely purged once their `expires_at` timestamp has passed.
    """
    __tablename__ = "revoked_tokens"

    id = Column(Integer, primary_key=True, index=True)
    jti = Column(String(36), unique=True, nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    revoked_at = Column(DateTime(timezone=True), server_default=func.now())

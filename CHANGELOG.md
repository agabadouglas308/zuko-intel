# Changelog

All notable changes to ZukoIntel are documented here.
This project adheres to [Semantic Versioning](https://semver.org/).

## [0.33.0] — Operational correctness fixes

### Fixed

- **Dev API proxy.** `frontend/vite.config.ts` (the config used by
  `npm run dev`) and the root mirror `vite.config.ts` now proxy every
  backend route prefix. Previously `/perception`, `/policy`, `/fleet`,
  `/tracks`, `/decision-audit`, `/reactive`, `/i18n`, `/nations`,
  `/compliance`, `/system`, `/reaction-policy`, `/effector`, `/tool` and
  `/admin` fell through to the SPA fallback under `npm run dev`.
- **Production API proxy.** `deploy/nginx.conf` and
  `deploy/nginx-baremetal.conf` now route `/policy` and `/effector`.
  Policy pages previously received `index.html` in the deployed stack.
- **Health probe.** `/health` runs `SELECT 1` instead of testing whether
  a Session object exists. It returns 503 with `status: "degraded"` and
  `database: "disconnected"` when PostgreSQL is unreachable, without
  leaking connection details.
- **Multi-vehicle gate.** Mission creation and the approval/execution
  PCS gate now check every assigned vehicle for failed state and the
  vehicle battery floor, not just the first airframe.
- **Reversible baseline migration.** The baseline downgrade now drops
  the PostgreSQL ENUM types it created. Previously
  `alembic downgrade base && alembic upgrade head` failed with
  `type "approvalstatus" already exists`.
- **Clean-install script exit status.** `scripts/verify_clean_install.sh`
  ended with `[[ ... ]] && echo ...`, which returned 1 on success under
  `set -e`. It now exits 0 and the full production-settings mission
  verification passes end to end.

### Added

- `tests/test_route_proxy_coverage.py` derives API prefixes from the
  routers and fails if Vite or either nginx config is missing one.
- `tests/test_health.py` pins connected and degraded health behaviour.
- `tests/test_vehicle_assignment_gate.py` covers secondary-vehicle
  battery, failed-state and unknown-vehicle rejection.
- CI now migrates a real PostgreSQL 16 database from zero to head,
  compares the migrated schema with the SQLAlchemy models, and proves the
  migrations are reversible (`downgrade base` → `upgrade head`).

### Documentation

- Test counts, token lifetime statements and version references now
  match the code.

## [0.32.0] — Real Perception Models

### Added

- **YOLO integration, live.** `YoloDetector` is installed, tested, and
  exercised against real images. `ultralytics` and CPU `torch` are
  documented in requirements.txt (two-step install; see file header).
- **Conservative COCO -> ZukoIntel class map.** Only `person` and
  vehicle-like classes are mapped. `airplane`, `bird`, and the rest
  fall through to `unknown`. COCO has no drone class; the previous
  speculative `airplane -> drone` mapping is removed.
- **`OpenCVHaarFaceDetector`** — frontal face detection.
- **`OpenCVHogPedestrianDetector`** — full-body pedestrian detection.
- **Custom drone detector scaffold.** `scripts/train_drone_detector.py`
  trains a YOLOv8n on a YOLO-format dataset; `scripts/DRONE_DATASET.md`
  documents dataset sourcing.
- **`scripts/make_sample_video.py`** — synthetic MP4 for pipeline demos.
- **CLI detector options expanded**: `{motion, null, haar, hog, yolo}`.
- **`--yolo-model` auto-resolution**: prefers `models/drone_yolov8n.pt`
  when present, else COCO `yolov8n.pt`.

### Tests

- `tests/test_yolo_detector.py` — 4 fast + 2 slow (marked `slow`).
- `tests/test_opencv_classical.py` — 5 tests.

### Honest limitation

This release ships COCO-class detection (person, vehicle). It does
NOT ship drone detection out of the box. COCO has no drone class.
Custom-trained model required; scaffold provided.

## [0.31.0] — Perception Producer, EKF, Decision Chain Closure

## [0.31.0] — Perception Producer, EKF, Decision Chain Closure

### Added

- **`src/perception/`** — a self-contained frame -> detection -> event
  pipeline that feeds the existing `/perception/events` API.
  - `FrameSource` ABC with three concrete sources: `SyntheticSource`,
    `VideoFileSource`, `WebcamSource`.
  - `Detector` ABC with three implementations: `NullDetector`,
    `OpenCVMotionDetector` (background subtraction, no ML),
    `YoloDetector` (import-guarded; requires `ultralytics`).
  - `Emitter` ABC with three sinks: `HttpEmitter`, `JsonlEmitter`,
    `CallableEmitter`.
  - `PixelToLocalProjector` — pinhole model + flat ground plane,
    converting pixel bboxes to local NED coordinates.
  - `PerceptionPipeline` — orchestrates the loop, tracks stats,
    tolerates detector exceptions.
  - `zukoperceive` CLI: `python -m src.perception.cli ...`

- **`src/simulation/ekf.py`** — a 7-state Extended Kalman Filter
  replacing the previous alpha-blend low-pass filter.
  - State vector: `[east, north, up, v_east, v_north, v_up, heading]`.
  - Constant-velocity motion model.
  - Measurement updates for GPS (e/n/u), barometer (u), compass
    (heading, with circular innovation wrapping).
  - Explicit 7x7 covariance matrix; three new uncertainty fields on
    `estimated_state()`: `position_uncertainty_m`,
    `altitude_uncertainty_m`, `heading_uncertainty_deg`.
  - Graceful sensor dropout: prediction-only when a sensor is missing;
    covariance grows, then shrinks when the sensor returns.
  - Joseph-form covariance update for numerical stability.
  - `EKFConfig` seeds measurement noise from `SensorSuite` defaults.

- **Decision chain closure on all terminal paths.** The
  `_close_decision_chains()` helper in `backend/services/mce_service.py`
  is now called from:
  - Successful mission completion (already was)
  - Explicit failure via `_fail_mission` (already was)
  - Internal abort during `_run_mission` (NEW)
  - External abort via `POST /missions/{id}/abort` (NEW)
  - Deny via `POST /missions/{id}/deny` (NEW)
  The helper is idempotent, so multiple terminal paths do not
  produce duplicate outcome nodes.

### Changed

- `VehicleSimulator.estimated_state()` now returns EKF output with
  three additional uncertainty fields. Shape is backward-compatible.
- `.gitignore` adds rules for review dumps, patch-session backups,
  and runtime artifacts (`logs/*.jsonl`, `sandbox_outputs/*.json`).
- `.pre-commit-config.yaml` bumps `check-added-large-files` limit
  from 500 KB to 1 MB.

### Tests

- `tests/test_perception_pipeline.py` — 15 tests covering sources,
  detectors, projector geometry, both emitters, and pipeline behavior
  including detector failure recovery and confidence filtering.
- `tests/test_ekf.py` — 18 tests for the filter in isolation.
- `tests/test_ekf_integration.py` — 10 tests for the VehicleSimulator
  integration (convergence, sensor loss, sensor recovery, reset,
  bounded operation under noise).
- `tests/test_decision_chain_closure.py` — 7 tests proving every
  terminal path closes the chain, plus idempotence.

- Full suite: **258 passing.**

## [0.28.0] — Layer 2 Closure

### Added

- **`src/agent_runtime/backends/`** — four mock vehicle backends
  implementing a common `CommandBackend` interface:
  - `MockFixedWingBackend` (idle, climbing, cruising, loitering,
    landing, landed)
  - `MockRoverBackend` (idle, moving, stopped, returning, blocking,
    warning)
  - `MockMaritimeBackend` (idle, underway, holding, returning, warning)
  - `MockTowerBackend` (idle, observing, warning)

- **`MockBackendBase`** — shared base class that takes a
  `CapabilityProfile`, records every accepted command, and refuses
  anything the profile forbids (defense in depth beyond the
  translator).

- **End-to-end test** (`tests/test_layer2_e2e.py`) proving the same
  pipeline handles all four vehicle classes and that each class
  produces a distinct command sequence from the same agnostic layer.

### Changed

- **`CommandPrimitive`** gains `LOITER` and `STOP`.
- **`MOBILITY_DEFAULT_COMMANDS`**:
  - `FIXED_WING` gains `LOITER` and `LAND`.
  - `ROVER` gains `STOP`.
  - `MARITIME` gains `STOP`.

### Architectural invariants locked in by this release

1. The mission engine treats every vehicle class as a first-class
   citizen — no class is privileged in code above Layer 2.
2. Capability profiles are the single source of truth for what a
   vehicle may be asked to do.
3. Backends enforce the profile as a safety net, so a translator
   bypass cannot violate the capability boundary.
4. Telemetry shape is uniform across classes; status vocabulary is
   class-specific.

## [0.27.0] and earlier

See git history.

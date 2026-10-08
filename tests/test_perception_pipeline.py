"""
Tests for the perception producer: sources, detectors, projector,
emitters, pipeline, and CLI-adjacent behavior.
"""
import json
import os
import tempfile
import uuid

import pytest

from src.perception.detectors.base import Detection
from src.perception.detectors.null import NullDetector
from src.perception.emitters.callable_emitter import CallableEmitter
from src.perception.emitters.jsonl import JsonlEmitter
from src.perception.pipeline import PerceptionPipeline
from src.perception.projector import (
    CameraIntrinsics,
    CameraPose,
    PixelToLocalProjector,
)
from src.perception.sources.synthetic import SyntheticSource


# ---------------------------------------------------------------------------
# Source
# ---------------------------------------------------------------------------

def test_synthetic_source_produces_frames():
    with SyntheticSource(num_frames=5, source_id="syn-1") as src:
        frames = []
        while True:
            f = src.read()
            if f is None:
                break
            frames.append(f)
        assert len(frames) == 5
        assert frames[0].source_id == "syn-1"
        assert frames[0].shape[0] == 480
        assert frames[0].shape[1] == 640


def test_synthetic_source_is_deterministic():
    with SyntheticSource(num_frames=3, seed=7) as a:
        fa = [a.read().data.copy() for _ in range(3)]
    with SyntheticSource(num_frames=3, seed=7) as b:
        fb = [b.read().data.copy() for _ in range(3)]
    for x, y in zip(fa, fb):
        assert (x == y).all()


# ---------------------------------------------------------------------------
# Detector
# ---------------------------------------------------------------------------

def test_null_detector_returns_nothing():
    with SyntheticSource(num_frames=1) as src:
        f = src.read()
    d = NullDetector()
    assert d.detect(f) == []


def test_opencv_motion_detector_finds_moving_blob():
    """The synthetic source draws a moving bright rectangle."""
    from src.perception.detectors.opencv_motion import OpenCVMotionDetector
    det = OpenCVMotionDetector(min_area=100, warmup_frames=2)
    with SyntheticSource(num_frames=10, num_objects=1) as src:
        all_detections = []
        while True:
            f = src.read()
            if f is None:
                break
            all_detections.extend(det.detect(f))
    # We should see at least some detections after warmup
    assert len(all_detections) >= 1
    for d in all_detections:
        assert d.class_name == "unknown"
        assert 0.0 < d.confidence <= 0.9
        x, y, w, h = d.bbox
        assert w > 0 and h > 0


# ---------------------------------------------------------------------------
# Projector
# ---------------------------------------------------------------------------

def test_projector_center_of_frame_looks_straight_ahead():
    """
    A detection at the center of the frame with the camera pitched down
    30° at 10 m altitude should project roughly 17.3 m ahead.
    """
    proj = PixelToLocalProjector(
        intrinsics=CameraIntrinsics(fov_h_deg=70, fov_v_deg=50),
        pose=CameraPose(x=0, y=0, z=10, heading_deg=0, pitch_deg=-30),
    )
    # bbox at exact center of a 640x480 frame
    result = proj.project((300, 220, 40, 40), (480, 640, 3))
    assert result is not None
    # 10 / tan(30°) ≈ 17.32
    assert abs(result["y"] - 17.32) < 0.5   # north
    assert abs(result["x"] - 0.0) < 0.5     # east
    assert result["z"] == 0.0


def test_projector_returns_none_when_looking_up():
    proj = PixelToLocalProjector(
        intrinsics=CameraIntrinsics(),
        pose=CameraPose(z=10, pitch_deg=+20),  # looking up
    )
    result = proj.project((300, 220, 40, 40), (480, 640, 3))
    assert result is None


def test_projector_offsets_east_when_detection_is_right_of_center():
    proj = PixelToLocalProjector(
        intrinsics=CameraIntrinsics(fov_h_deg=70, fov_v_deg=50),
        pose=CameraPose(z=10, heading_deg=0, pitch_deg=-30),
    )
    center = proj.project((300, 220, 40, 40), (480, 640, 3))
    right  = proj.project((520, 220, 40, 40), (480, 640, 3))
    assert right["x"] > center["x"]


def test_projector_pose_update_changes_result():
    proj = PixelToLocalProjector(
        intrinsics=CameraIntrinsics(),
        pose=CameraPose(z=10, heading_deg=0, pitch_deg=-30),
    )
    before = proj.project((300, 220, 40, 40), (480, 640, 3))
    proj.update_pose(CameraPose(x=100, y=50, z=10, heading_deg=90, pitch_deg=-30))
    after = proj.project((300, 220, 40, 40), (480, 640, 3))
    assert before != after


# ---------------------------------------------------------------------------
# Emitter
# ---------------------------------------------------------------------------

def test_callable_emitter_collects_events():
    collected = []
    e = CallableEmitter(collected.append)
    assert e.emit({"a": 1}) is True
    assert e.emit({"a": 2}) is True
    assert len(collected) == 2
    assert e.count == 2


def test_jsonl_emitter_writes_one_line_per_event():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "out.jsonl")
        e = JsonlEmitter(path=path)
        assert e.emit({"id": 1, "x": 1.5}) is True
        assert e.emit({"id": 2, "x": 2.5}) is True
        e.close()
        with open(path) as f:
            lines = [json.loads(ln) for ln in f if ln.strip()]
        assert len(lines) == 2
        assert lines[0]["id"] == 1
        assert lines[1]["x"] == 2.5


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

class FixedDetector:
    """Returns one detection per frame with a fixed bbox."""
    def __init__(self, class_name="unknown", confidence=0.8):
        self.class_name = class_name
        self.confidence = confidence
        self.calls = 0

    def detect(self, frame):
        self.calls += 1
        return [Detection(
            bbox=(300, 220, 40, 40),
            class_name=self.class_name,
            confidence=self.confidence,
        )]


def test_pipeline_end_to_end_synthetic():
    collected = []
    emitter = CallableEmitter(collected.append)
    pipeline = PerceptionPipeline(
        source=SyntheticSource(num_frames=5, source_id="pipe-1"),
        detector=FixedDetector(class_name="vehicle", confidence=0.75),
        emitter=emitter,
        projector=PixelToLocalProjector(
            intrinsics=CameraIntrinsics(),
            pose=CameraPose(z=10, heading_deg=0, pitch_deg=-30),
        ),
    )
    stats = pipeline.run()

    assert stats.frames_read == 5
    assert stats.detections_total == 5
    assert stats.detections_emitted == 5
    assert stats.detections_projected == 5
    assert stats.emit_failures == 0

    # Every event must have the required fields
    for e in collected:
        assert e["sensor_id"] == "pipe-1"
        assert e["sensor_type"] == "camera"
        assert e["object_class"] == "vehicle"
        assert 0.0 < e["confidence"] <= 1.0
        assert "local_x" in e and "local_y" in e and "local_z" in e
        assert "bbox" in e["details"]


def test_pipeline_respects_min_confidence():
    collected = []
    emitter = CallableEmitter(collected.append)
    pipeline = PerceptionPipeline(
        source=SyntheticSource(num_frames=3, source_id="pipe-2"),
        detector=FixedDetector(confidence=0.10),   # below threshold
        emitter=emitter,
        min_confidence=0.25,
    )
    stats = pipeline.run()
    assert stats.detections_total == 3
    assert stats.detections_emitted == 0


def test_pipeline_survives_detector_exception():
    class BadDetector:
        def __init__(self):
            self.calls = 0
        def detect(self, frame):
            self.calls += 1
            raise RuntimeError("boom")

    collected = []
    pipeline = PerceptionPipeline(
        source=SyntheticSource(num_frames=3, source_id="pipe-3"),
        detector=BadDetector(),
        emitter=CallableEmitter(collected.append),
    )
    stats = pipeline.run()
    assert stats.frames_read == 3
    assert stats.frames_skipped == 3
    assert stats.detections_emitted == 0


def test_pipeline_respects_max_frames():
    collected = []
    pipeline = PerceptionPipeline(
        source=SyntheticSource(num_frames=100, source_id="pipe-4"),
        detector=FixedDetector(),
        emitter=CallableEmitter(collected.append),
    )
    stats = pipeline.run(max_frames=4)
    assert stats.frames_read == 4
    assert len(collected) == 4


def test_pipeline_sensor_type_validation():
    with pytest.raises(ValueError):
        PerceptionPipeline(
            source=SyntheticSource(num_frames=1),
            detector=NullDetector(),
            emitter=CallableEmitter(lambda e: None),
            sensor_type="not_a_real_sensor",
        )

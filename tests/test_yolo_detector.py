"""
Tests for YoloDetector.
Skips slow tests if ultralytics is not installed or weights unavailable.
"""
import urllib.request

import numpy as np
import pytest

from src.perception.frame import Frame
from src.perception.detectors.base import Detection


# ---------------------------------------------------------------------------
# Fast: interface + class map (no inference)
# ---------------------------------------------------------------------------

def test_module_imports_cleanly():
    import src.perception.detectors.yolo as yolo_mod
    assert hasattr(yolo_mod, "YoloDetector")
    assert hasattr(yolo_mod, "_COCO_TO_ZUKO")


def test_class_map_is_conservative():
    """COCO must not claim drone detection."""
    from src.perception.detectors.yolo import _COCO_TO_ZUKO
    assert _COCO_TO_ZUKO.get("airplane") is None
    assert _COCO_TO_ZUKO.get("bird") is None
    assert _COCO_TO_ZUKO.get("person") == "person"
    assert _COCO_TO_ZUKO.get("car") == "vehicle"
    assert _COCO_TO_ZUKO.get("truck") == "vehicle"


def test_resolve_explicit_path():
    from src.perception.detectors.yolo import _resolve_model_path
    assert _resolve_model_path("/tmp/custom.pt") == "/tmp/custom.pt"


def test_resolve_default_is_coco_when_no_custom_model(monkeypatch):
    import src.perception.detectors.yolo as yolo_mod
    monkeypatch.setattr(yolo_mod, "_CUSTOM_MODEL_CANDIDATES", [])
    assert yolo_mod._resolve_model_path(None) == yolo_mod._DEFAULT_COCO_MODEL


def test_resolve_default_prefers_existing_custom_model(tmp_path, monkeypatch):
    import src.perception.detectors.yolo as yolo_mod
    custom = tmp_path / "drone.pt"
    custom.touch()
    monkeypatch.setattr(yolo_mod, "_CUSTOM_MODEL_CANDIDATES", [str(custom)])
    assert yolo_mod._resolve_model_path(None) == str(custom)


# ---------------------------------------------------------------------------
# Slow: real inference
# ---------------------------------------------------------------------------

@pytest.mark.slow
def test_yolo_blank_frame_no_detections():
    pytest.importorskip("ultralytics")
    from src.perception.detectors.yolo import YoloDetector
    # This test checks baseline COCO behavior regardless of local custom
    # weights in models/.
    det = YoloDetector(model_path="yolov8n.pt", conf_threshold=0.5, verbose=False)
    blank = np.full((480, 640, 3), 255, dtype=np.uint8)
    frame = Frame(data=blank, index=0, source_id="test-blank")
    assert det.detect(frame) == []


@pytest.mark.slow
def test_yolo_classifies_bus_jpg(tmp_path):
    pytest.importorskip("ultralytics")
    import cv2
    from src.perception.detectors.yolo import YoloDetector

    cache = tmp_path / "bus.jpg"
    try:
        urllib.request.urlretrieve(
            "https://ultralytics.com/images/bus.jpg", str(cache)
        )
    except Exception as e:
        pytest.skip(f"could not download test image: {e}")

    img = cv2.imread(str(cache))
    assert img is not None
    frame = Frame(data=img, index=0, source_id="test-bus")

    # The assertions below are specifically about COCO's person/vehicle
    # classes, so pin the baseline model instead of auto-discovering local
    # custom UAV/UGV weights.
    det = YoloDetector(model_path="yolov8n.pt", conf_threshold=0.25, verbose=False)
    detections = det.detect(frame)

    assert len(detections) > 0
    labels = {d.class_name for d in detections}
    assert "person" in labels, f"labels: {labels}"
    assert "vehicle" in labels, f"labels: {labels}"
    assert "drone" not in labels, f"COCO must not claim drone: {labels}"

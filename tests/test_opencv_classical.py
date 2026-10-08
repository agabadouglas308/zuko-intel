"""
Tests for Haar face and HOG pedestrian detectors.
"""
import numpy as np

from src.perception.detectors.base import Detection
from src.perception.detectors.opencv_haar import OpenCVHaarFaceDetector
from src.perception.detectors.opencv_hog import OpenCVHogPedestrianDetector
from src.perception.frame import Frame


def _blank(w=640, h=480):
    return Frame(
        data=np.full((h, w, 3), 128, dtype=np.uint8),
        index=0, source_id="test-blank",
    )


def test_haar_constructs():
    assert OpenCVHaarFaceDetector().info()["kind"] == "haar_face"


def test_haar_empty_on_blank():
    assert OpenCVHaarFaceDetector().detect(_blank()) == []


def test_hog_constructs():
    assert OpenCVHogPedestrianDetector().info()["kind"] == "hog_pedestrian"


def test_hog_empty_on_blank():
    assert OpenCVHogPedestrianDetector().detect(_blank()) == []


def test_hog_confidence_bounded_on_noise():
    rng = np.random.default_rng(42)
    noisy = Frame(
        data=rng.integers(0, 255, size=(480, 640, 3), dtype=np.uint8),
        index=0, source_id="test-noise",
    )
    d = OpenCVHogPedestrianDetector()
    for det in d.detect(noisy):
        assert isinstance(det, Detection)
        assert det.class_name == "person"
        assert 0.3 <= det.confidence <= 0.9

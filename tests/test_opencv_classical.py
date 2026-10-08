"""
Tests for Haar face and HOG pedestrian detectors.

These detectors require OpenCV 4.x. OpenCV 5.x reorganized the
objdetect module and removed CascadeClassifier / HOGDescriptor from
the top-level cv2 namespace. The tests skip cleanly on 5.x so that
CI passes regardless of what pip resolves.
"""
import numpy as np
import pytest
import cv2

from src.perception.detectors.base import Detection
from src.perception.frame import Frame


# ---------------------------------------------------------------------------
# Version gate — skip the whole file if cv2 lacks the classical API
# ---------------------------------------------------------------------------

_OPENCV_MAJOR = int(cv2.__version__.split(".")[0])
_HAS_CLASSICAL_API = (
    hasattr(cv2, "CascadeClassifier") and hasattr(cv2, "HOGDescriptor")
)

pytestmark = pytest.mark.skipif(
    not _HAS_CLASSICAL_API,
    reason=f"OpenCV {cv2.__version__} lacks CascadeClassifier/HOGDescriptor "
           f"(removed in 5.x). Pin opencv-python-headless<5.0 to run these.",
)


def _blank(w=640, h=480):
    return Frame(
        data=np.full((h, w, 3), 128, dtype=np.uint8),
        index=0, source_id="test-blank",
    )


# ---------------------------------------------------------------------------
# Haar face
# ---------------------------------------------------------------------------

def test_haar_constructs():
    from src.perception.detectors.opencv_haar import OpenCVHaarFaceDetector
    assert OpenCVHaarFaceDetector().info()["kind"] == "haar_face"


def test_haar_empty_on_blank():
    from src.perception.detectors.opencv_haar import OpenCVHaarFaceDetector
    assert OpenCVHaarFaceDetector().detect(_blank()) == []


# ---------------------------------------------------------------------------
# HOG pedestrian
# ---------------------------------------------------------------------------

def test_hog_constructs():
    from src.perception.detectors.opencv_hog import OpenCVHogPedestrianDetector
    assert OpenCVHogPedestrianDetector().info()["kind"] == "hog_pedestrian"


def test_hog_empty_on_blank():
    from src.perception.detectors.opencv_hog import OpenCVHogPedestrianDetector
    assert OpenCVHogPedestrianDetector().detect(_blank()) == []


def test_hog_confidence_bounded_on_noise():
    from src.perception.detectors.opencv_hog import OpenCVHogPedestrianDetector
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

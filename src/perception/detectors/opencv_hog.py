"""
OpenCVHogPedestrianDetector — full-body pedestrian detection via HOG+SVM.

Descriptor and SVM weights ship with OpenCV (trained on INRIA Person).
No download, works offline.

Honest limitations:
  - Upright, walking pedestrians only.
  - Poor on small objects (<40x80 px).
  - Slow on large frames; keep to <720p for real-time.

Emitted class: "person".
"""
import logging
from typing import Dict, List

from src.perception.detectors.base import Detection, Detector
from src.perception.frame import Frame

logger = logging.getLogger("perception.detector.hog")


class OpenCVHogPedestrianDetector(Detector):
    def __init__(
        self,
        win_stride: tuple = (8, 8),
        padding: tuple = (4, 4),
        scale: float = 1.05,
        hit_threshold: float = 0.0,
    ):
        import cv2
        self.hog = cv2.HOGDescriptor()
        self.hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
        self.win_stride = win_stride
        self.padding = padding
        self.scale = scale
        self.hit_threshold = hit_threshold

    def detect(self, frame: Frame) -> List[Detection]:
        rects, weights = self.hog.detectMultiScale(
            frame.data,
            winStride=self.win_stride,
            padding=self.padding,
            scale=self.scale,
            hitThreshold=self.hit_threshold,
        )
        out: List[Detection] = []
        for (x, y, w, h), weight in zip(rects, weights):
            conf = float(max(0.3, min(0.9, 0.5 + weight / 5.0)))
            out.append(Detection(
                bbox=(int(x), int(y), int(w), int(h)),
                class_name="person",
                confidence=round(conf, 3),
                extra={
                    "detector": "hog_pedestrian",
                    "hog_weight": round(float(weight), 3),
                },
            ))
        return out

    def info(self) -> Dict:
        return {"kind": "hog_pedestrian"}

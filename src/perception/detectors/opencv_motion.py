"""
OpenCVMotionDetector — finds moving regions via background subtraction.

No machine learning. Uses cv2.createBackgroundSubtractorMOG2 to build a
background model, then finds contours of the foreground mask. Any blob
larger than min_area becomes a Detection of class "unknown".

This is enough to prove the pipeline end-to-end and works on any
machine with opencv-python-headless. A YOLO detector slots in later
behind the same interface.
"""
import logging
from typing import List, Optional

import numpy as np

from src.perception.detectors.base import Detection, Detector
from src.perception.frame import Frame

logger = logging.getLogger("perception.detector.motion")


class OpenCVMotionDetector(Detector):
    def __init__(
        self,
        min_area: int = 400,
        history: int = 200,
        var_threshold: float = 16.0,
        detect_shadows: bool = False,
        warmup_frames: int = 5,
    ):
        self.min_area = min_area
        self.history = history
        self.var_threshold = var_threshold
        self.detect_shadows = detect_shadows
        self.warmup_frames = warmup_frames
        self._bg = None
        self._seen = 0

    def _ensure_bg(self):
        if self._bg is None:
            import cv2
            self._bg = cv2.createBackgroundSubtractorMOG2(
                history=self.history,
                varThreshold=self.var_threshold,
                detectShadows=self.detect_shadows,
            )

    def detect(self, frame: Frame) -> List[Detection]:
        import cv2
        self._ensure_bg()

        self._seen += 1
        mask = self._bg.apply(frame.data)

        # Suppress noise while the background model warms up
        if self._seen <= self.warmup_frames:
            return []

        # Clean the mask: remove speckle, fill small holes
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_DILATE, kernel, iterations=2)

        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        detections: List[Detection] = []
        h_frame, w_frame = frame.data.shape[:2]
        total_px = float(h_frame * w_frame)

        for c in contours:
            area = cv2.contourArea(c)
            if area < self.min_area:
                continue
            x, y, w, h = cv2.boundingRect(c)
            # Confidence is a heuristic: larger blobs → higher confidence,
            # capped at 0.9 so we never claim certainty about an unknown class.
            conf = float(min(0.9, 0.3 + (area / total_px) * 5.0))
            detections.append(Detection(
                bbox=(x, y, w, h),
                class_name="unknown",
                confidence=round(conf, 3),
                extra={"area_px": int(area), "detector": "opencv_motion"},
            ))

        return detections

    def reset(self) -> None:
        self._bg = None
        self._seen = 0

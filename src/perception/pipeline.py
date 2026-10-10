"""
PerceptionPipeline — the wire between source, detector, projector, emitter.

Responsibilities:
  - Pull frames from the source
  - Run the detector on each frame
  - Project each detection to a local NED coordinate
  - Build a payload matching POST /perception/events
  - Hand the payload to the emitter

Non-responsibilities (deliberately):
  - Does not validate the event against PerceptionService rules
  - Does not classify threat (UnderstandingService does that on ingest)
  - Does not propose missions (ReactiveMissionProposer does that)
  - Does not know about vehicles or missions

The pipeline is a producer. Everything downstream already exists.
"""
import logging
import math
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from src.perception.detectors.base import Detector, Detection
from src.perception.emitters.base import Emitter
from src.perception.frame import Frame
from src.perception.projector import CameraPose, PixelToLocalProjector
from src.perception.sources.base import FrameSource

logger = logging.getLogger("perception.pipeline")


# ---------------------------------------------------------------------------
# Geographic origin — mirrors backend/config.py SIM_ORIGIN_*
# ---------------------------------------------------------------------------
_M_PER_DEG_LAT = 111320.0


def _local_ned_to_wgs84(x_east: float, y_north: float, z_up: float) -> Dict[str, float]:
    """
    Convert local NED (east, north, up) to WGS-84 using the same
    origin the backend uses. Reads from the environment so the pipeline
    and the backend stay in sync without a shared config file.
    """
    lat0 = float(os.getenv("SIM_ORIGIN_LAT", "51.5074"))
    lng0 = float(os.getenv("SIM_ORIGIN_LNG", "-0.1278"))
    alt0 = float(os.getenv("SIM_ORIGIN_ALT_MSL", "0.0"))

    lat = lat0 + y_north / _M_PER_DEG_LAT
    lng = lng0 + x_east / (_M_PER_DEG_LAT * math.cos(math.radians(lat0)))
    alt_msl = alt0 + z_up
    return {"lat": round(lat, 7), "lng": round(lng, 7), "alt_msl": round(alt_msl, 3)}


# Fields that must be present in an event payload for POST /perception/events.
_REQUIRED_EVENT_FIELDS = {"sensor_id", "sensor_type", "object_class", "confidence"}


@dataclass
class PipelineStats:
    frames_read: int = 0
    frames_skipped: int = 0
    detections_total: int = 0
    detections_emitted: int = 0
    detections_projected: int = 0
    emit_failures: int = 0
    started_at: float = 0.0
    finished_at: float = 0.0

    @property
    def duration_s(self) -> float:
        if not self.finished_at or not self.started_at:
            return 0.0
        return round(self.finished_at - self.started_at, 2)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "frames_read": self.frames_read,
            "frames_skipped": self.frames_skipped,
            "detections_total": self.detections_total,
            "detections_emitted": self.detections_emitted,
            "detections_projected": self.detections_projected,
            "emit_failures": self.emit_failures,
            "duration_s": self.duration_s,
        }


class PerceptionPipeline:
    def __init__(
        self,
        source: FrameSource,
        detector: Detector,
        emitter: Emitter,
        projector: Optional[PixelToLocalProjector] = None,
        sensor_type: str = "camera",
        pose_provider: Optional[Callable[[], CameraPose]] = None,
        min_confidence: float = 0.25,
        event_details_extra: Optional[Dict[str, Any]] = None,
        context: Optional[Dict[str, Any]] = None,
    ):
        # sensor_type must be one of the values PerceptionService accepts
        if sensor_type not in {"camera", "thermal", "lidar", "acoustic", "radar", "rf"}:
            raise ValueError(f"Unsupported sensor_type: {sensor_type}")

        self.source = source
        self.detector = detector
        self.emitter = emitter
        self.projector = projector or PixelToLocalProjector()
        self.sensor_type = sensor_type
        self.pose_provider = pose_provider
        self.min_confidence = min_confidence
        self.event_details_extra = event_details_extra or {}
        # Fixed context attached to every emitted event. Keys are the
        # vocabulary UnderstandingService.assess() reads.
        self.context = context or {}
        self.stats = PipelineStats()

    # ------------------------------------------------------------------
    # Payload construction
    # ------------------------------------------------------------------
    def _to_event(self, detection: Detection, frame: Frame) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "sensor_id": self.source.source_id,
            "sensor_type": self.sensor_type,
            "object_class": detection.class_name,
            "confidence": float(detection.confidence),
            "details": {
                "bbox": list(detection.bbox),
                "frame_index": frame.index,
                "frame_timestamp": frame.timestamp,
                **detection.extra,
                **self.event_details_extra,
            },
        }
        if self.context:
            payload["context"] = dict(self.context)

        # Optional projection to local NED
        projected = None
        if self.projector is not None:
            projected = self.projector.project(detection.bbox, frame.shape)
        if projected is not None:
            payload["local_x"] = projected["x"]
            payload["local_y"] = projected["y"]
            payload["local_z"] = projected["z"]
            self.stats.detections_projected += 1

            # Also compute WGS-84 so tracks get lat/lng for proximity
            # ranking and the Live Threat Map.
            global_pt = _local_ned_to_wgs84(
                projected["x"], projected["y"], projected["z"],
            )
            payload["lat"] = global_pt["lat"]
            payload["lng"] = global_pt["lng"]
            payload["alt_msl"] = global_pt["alt_msl"]

        return payload

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------
    def run(
        self,
        max_frames: Optional[int] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_frame: Optional[Callable[[Frame, List[Detection]], None]] = None,
    ) -> PipelineStats:
        """
        Run the pipeline until the source is exhausted or max_frames reached.

        Returns the pipeline stats object.
        """
        self.stats = PipelineStats(started_at=time.time())

        self.source.open()
        try:
            while True:
                if max_frames is not None and self.stats.frames_read >= max_frames:
                    break

                frame = self.source.read()
                if frame is None:
                    break
                self.stats.frames_read += 1

                # Refresh camera pose from live telemetry if available
                if self.pose_provider is not None:
                    try:
                        pose = self.pose_provider()
                        if pose is not None:
                            self.projector.update_pose(pose)
                    except Exception:
                        logger.exception("pose_provider failed")

                try:
                    detections = self.detector.detect(frame)
                except Exception:
                    logger.exception("Detector failed on frame %d", frame.index)
                    self.stats.frames_skipped += 1
                    continue

                self.stats.detections_total += len(detections)

                if on_frame is not None:
                    try:
                        on_frame(frame, detections)
                    except Exception:
                        logger.exception("on_frame callback failed")

                for det in detections:
                    if det.confidence < self.min_confidence:
                        continue
                    event = self._to_event(det, frame)
                    ok = self.emitter.emit(event)
                    if ok:
                        self.stats.detections_emitted += 1
                        if on_event is not None:
                            try:
                                on_event(event)
                            except Exception:
                                logger.exception("on_event callback failed")
                    else:
                        self.stats.emit_failures += 1
        finally:
            self.source.close()
            self.emitter.close()
            self.stats.finished_at = time.time()

        return self.stats

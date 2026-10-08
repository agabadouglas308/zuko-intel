"""
PixelToLocalProjector — maps a detection's pixel bbox to a local NED
(North-East-Down) coordinate using a simple pinhole model and a flat
ground plane assumption.

This is intentionally simple. It exists to prove the pipeline carries
positional information from the camera to the event, not to be a
survey-grade geolocation solution.

Model:
    - Camera is at (x, y, z) in the local frame, heading h, pitch p
    - Pitch is negative when looking down
    - Detection center offset from frame center → angular offset
    - Ray from the camera at that angle intersects the ground plane z=0
    - Horizontal distance = camera_z / tan(depression_angle)

Coordinate conventions (match the simulator):
    x = east (meters)
    y = north (meters)
    z = up (meters AGL)

Heading is degrees clockwise from north (0 = north, 90 = east).
"""
import math
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple


@dataclass
class CameraPose:
    x: float = 0.0
    y: float = 0.0
    z: float = 10.0            # altitude AGL
    heading_deg: float = 0.0
    pitch_deg: float = -30.0   # negative = looking down


@dataclass
class CameraIntrinsics:
    fov_h_deg: float = 70.0
    fov_v_deg: float = 50.0


class PixelToLocalProjector:
    def __init__(self, intrinsics: Optional[CameraIntrinsics] = None,
                 pose: Optional[CameraPose] = None):
        self.intrinsics = intrinsics or CameraIntrinsics()
        self.pose = pose or CameraPose()

    def update_pose(self, pose: CameraPose) -> None:
        """Called by the pipeline between frames when live telemetry is available."""
        self.pose = pose

    def project(
        self,
        bbox: Tuple[int, int, int, int],
        frame_shape: Tuple[int, int, int],
    ) -> Optional[Dict[str, float]]:
        """
        Return {'x': east_m, 'y': north_m, 'z': up_m} for the detection,
        or None if the geometry is degenerate (e.g. camera pointing up).
        """
        h_frame, w_frame = frame_shape[:2]
        x, y, w, h = bbox
        cx = x + w / 2.0
        cy = y + h / 2.0

        # Normalised offsets from frame center, in [-1, 1]
        # +cy points *down* in image space (image y grows downward)
        ndc_x = (cx - w_frame / 2.0) / (w_frame / 2.0)
        ndc_y = (cy - h_frame / 2.0) / (h_frame / 2.0)

        # Angular offset from optical axis, in degrees
        yaw_off = ndc_x * (self.intrinsics.fov_h_deg / 2.0)
        pitch_off = ndc_y * (self.intrinsics.fov_v_deg / 2.0)

        # Total depression angle of the ray below horizontal
        # Camera pitch is negative when looking down
        depression_deg = -self.pose.pitch_deg + pitch_off

        # If the ray is at or above horizontal, it never hits the ground
        if depression_deg <= 0.5:
            return None

        depression_rad = math.radians(depression_deg)
        horiz_dist = self.pose.z / math.tan(depression_rad)

        # Compose camera heading with the yaw offset of the detection
        bearing_deg = self.pose.heading_deg + yaw_off
        bearing_rad = math.radians(bearing_deg)

        # In this convention, x=east, y=north, heading 0=north
        east = self.pose.x + horiz_dist * math.sin(bearing_rad)
        north = self.pose.y + horiz_dist * math.cos(bearing_rad)

        return {
            "x": round(east, 3),
            "y": round(north, 3),
            "z": 0.0,   # ground plane
        }

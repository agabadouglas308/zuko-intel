#!/usr/bin/env python3
"""
zukoperceive — run a perception pipeline from the command line.

Examples:

  # Synthetic source, JSONL output (no backend needed)
  python -m src.perception.cli \
      --source synthetic --sensor-id sim-cam \
      --emit jsonl --output logs/perception.jsonl \
      --duration 5

  # Video file, emit to running backend
  python -m src.perception.cli \
      --source video --path sample.mp4 --sensor-id cam-01 \
      --emit http --api-base http://localhost:8001

  # Webcam, emit to running backend
  python -m src.perception.cli \
      --source webcam --device 0 --sensor-id webcam-01 \
      --emit http
"""
import argparse
import json
import logging
import os
import sys
import time
from typing import Optional

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from src.perception.detectors.opencv_motion import OpenCVMotionDetector
from src.perception.detectors.null import NullDetector
from src.perception.emitters.callable_emitter import CallableEmitter
from src.perception.emitters.http import HttpEmitter
from src.perception.emitters.jsonl import JsonlEmitter
from src.perception.pipeline import PerceptionPipeline
from src.perception.projector import CameraIntrinsics, CameraPose, PixelToLocalProjector
from src.perception.sources.synthetic import SyntheticSource
from src.perception.sources.video_file import VideoFileSource
from src.perception.sources.webcam import WebcamSource


def _build_source(args):
    if args.source == "synthetic":
        return SyntheticSource(
            num_frames=args.duration * args.synthetic_fps if args.duration else 60,
            fps=args.synthetic_fps,
            num_objects=args.synthetic_objects,
            source_id=args.sensor_id,
        )
    if args.source == "video":
        if not args.path:
            raise SystemExit("--path is required for --source video")
        return VideoFileSource(args.path, source_id=args.sensor_id, loop=args.loop)
    if args.source == "webcam":
        return WebcamSource(device=args.device, source_id=args.sensor_id)
    raise SystemExit(f"Unknown source: {args.source}")


def _build_detector(args):
    if args.detector == "null":
        return NullDetector()
    if args.detector == "motion":
        return OpenCVMotionDetector(min_area=args.min_area)
    if args.detector == "haar":
        from src.perception.detectors.opencv_haar import OpenCVHaarFaceDetector
        return OpenCVHaarFaceDetector()
    if args.detector == "hog":
        from src.perception.detectors.opencv_hog import OpenCVHogPedestrianDetector
        return OpenCVHogPedestrianDetector()
    if args.detector == "yolo":
        from src.perception.detectors.yolo import YoloDetector
        return YoloDetector(
            model_path=args.yolo_model or None,
            conf_threshold=args.min_confidence,
        )
    raise SystemExit(f"Unknown detector: {args.detector}")


def _build_emitter(args):
    if args.emit == "jsonl":
        return JsonlEmitter(path=args.output)
    if args.emit == "http":
        token = args.token or os.getenv("ZUKO_API_TOKEN")
        if not token:
            # Try to log in with defaults if a username/password was given
            if args.username and args.password:
                import httpx
                r = httpx.post(
                    f"{args.api_base.rstrip('/')}/auth/login",
                    data={"username": args.username, "password": args.password},
                    timeout=10.0,
                )
                if r.status_code != 200:
                    raise SystemExit(f"Login failed: {r.status_code} {r.text}")
                token = r.json()["access_token"]
            else:
                raise SystemExit(
                    "HTTP emit requires --token or --username/--password, "
                    "or ZUKO_API_TOKEN in the environment."
                )
        return HttpEmitter(api_base=args.api_base, token=token)
    if args.emit == "stdout":
        return CallableEmitter(lambda e: print(json.dumps(e, default=str)))
    raise SystemExit(f"Unknown emitter: {args.emit}")


def _build_pose(args) -> CameraPose:
    return CameraPose(
        x=args.cam_x,
        y=args.cam_y,
        z=args.cam_z,
        heading_deg=args.cam_heading,
        pitch_deg=args.cam_pitch,
    )


def main():
    parser = argparse.ArgumentParser(description="zukoperceive — perception pipeline runner")
    parser.add_argument("--source", choices=["synthetic", "video", "webcam"], default="synthetic")
    parser.add_argument("--path", help="video file or RTSP URL (for --source video)")
    parser.add_argument("--device", type=int, default=0, help="webcam device index")
    parser.add_argument("--loop", action="store_true", help="loop video files")

    parser.add_argument("--sensor-id", default="cam-01")
    parser.add_argument("--sensor-type", default="camera",
                        choices=["camera", "thermal", "lidar", "acoustic", "radar", "rf"])

    parser.add_argument(
        "--detector",
        choices=["motion", "null", "yolo", "haar", "hog"],
        default="motion",
    )
    parser.add_argument("--min-area", type=int, default=400, help="motion detector min blob area")
    parser.add_argument("--min-confidence", type=float, default=0.25)
    parser.add_argument(
        "--yolo-model",
        default=None,
        help="YOLO weights path. Omit to auto-resolve: prefers "
             "models/drone_yolov8n.pt if present, else yolov8n.pt (COCO).",
    )

    parser.add_argument("--emit", choices=["jsonl", "http", "stdout"], default="jsonl")
    parser.add_argument("--output", default="logs/perception.jsonl")
    parser.add_argument("--api-base", default="http://localhost:8001")
    parser.add_argument("--token", help="JWT for HTTP emit")
    parser.add_argument("--username", help="login for HTTP emit")
    parser.add_argument("--password", help="login for HTTP emit")

    parser.add_argument("--duration", type=int, default=5,
                        help="seconds to run (synthetic source) or max runtime")
    parser.add_argument("--max-frames", type=int, default=None)
    parser.add_argument("--synthetic-fps", type=float, default=10.0)
    parser.add_argument("--synthetic-objects", type=int, default=1)

    parser.add_argument("--cam-x", type=float, default=0.0)
    parser.add_argument("--cam-y", type=float, default=0.0)
    parser.add_argument("--cam-z", type=float, default=10.0)
    parser.add_argument("--cam-heading", type=float, default=0.0)
    parser.add_argument("--cam-pitch", type=float, default=-30.0)
    parser.add_argument("--fov-h", type=float, default=70.0)
    parser.add_argument("--fov-v", type=float, default=50.0)

    parser.add_argument(
        "--link-drop",
        default=None,
        help="Simulate a link outage. Format: 'FRAME_START:FRAME_END'. "
             "Example: '10:30' drops the link between frames 10 and 30 "
             "and flushes buffered events on restore. Only valid with "
             "--emit http.",
    )

    parser.add_argument(
        "--context-file",
        default=None,
        help="Path to a JSON file with classification context "
             "(is_daylight, site_zone, baseline_speed_mps, repeat_offender, ...). "
             "Attached to every emitted event; the backend uses it to "
             "classify threat level.",
    )

    parser.add_argument("-v", "--verbose", action="store_true")

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-5s %(name)s: %(message)s",
    )

    # Load optional context
    pipeline_context = None
    if args.context_file:
        import json as _json
        with open(args.context_file) as f:
            pipeline_context = _json.load(f)
        print(f"[zukoperceive] loaded context from {args.context_file}")

    source = _build_source(args)
    detector = _build_detector(args)
    emitter = _build_emitter(args)

    # Parse --link-drop into a (start, end) frame window
    link_drop = None
    if args.link_drop:
        from src.perception.emitters.buffered import BufferedEmitter
        try:
            start_s, end_s = args.link_drop.split(":")
            link_drop = (int(start_s), int(end_s))
        except Exception:
            raise SystemExit("--link-drop must be FRAME_START:FRAME_END")
        emitter = BufferedEmitter(inner=emitter, capacity=5000, link_up=True)
        print(f"[zukoperceive] link drop scheduled: frames {link_drop[0]}-{link_drop[1]}")
    projector = PixelToLocalProjector(
        intrinsics=CameraIntrinsics(fov_h_deg=args.fov_h, fov_v_deg=args.fov_v),
        pose=_build_pose(args),
    )

    pipeline = PerceptionPipeline(
        source=source,
        detector=detector,
        emitter=emitter,
        projector=projector,
        sensor_type=args.sensor_type,
        min_confidence=args.min_confidence,
        context=pipeline_context,
    )

    print(f"[zukoperceive] source={args.source} detector={args.detector} emit={args.emit}")

    started = time.time()
    # If a link-drop is scheduled, install an on_frame callback that
    # toggles the buffer's link state at the right frame indices.
    on_frame = None
    if link_drop is not None:
        start_f, end_f = link_drop
        state = {"down": False}

        def on_frame(frame, detections):
            if start_f <= frame.index < end_f and not state["down"]:
                state["down"] = True
                emitter.set_link(False)
            elif frame.index >= end_f and state["down"]:
                state["down"] = False
                emitter.set_link(True)   # triggers flush

    stats = pipeline.run(max_frames=args.max_frames, on_frame=on_frame)

    print()
    print(f"[zukoperceive] frames_read       {stats.frames_read}")
    print(f"[zukoperceive] detections_total  {stats.detections_total}")
    print(f"[zukoperceive] emitted           {stats.detections_emitted}")
    print(f"[zukoperceive] projected         {stats.detections_projected}")
    print(f"[zukoperceive] emit_failures     {stats.emit_failures}")
    print(f"[zukoperceive] duration_s        {stats.duration_s}")

    if link_drop is not None:
        try:
            s = emitter.stats
            print(f"[zukoperceive] link forwarded    {s['forwarded']}")
            print(f"[zukoperceive] link buffered     {s['buffered_total']}")
            print(f"[zukoperceive] link dropped      {s['dropped']}")
            print(f"[zukoperceive] link pending      {s['pending']}")
        except Exception:
            pass


if __name__ == "__main__":
    main()

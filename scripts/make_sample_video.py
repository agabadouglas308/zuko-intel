#!/usr/bin/env python3
"""Generate a short synthetic MP4 for exercising the video pipeline."""
import argparse
import math
import os

import cv2
import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", default="sample.mp4")
    ap.add_argument("--seconds", type=int, default=8)
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--height", type=int, default=480)
    args = ap.parse_args()

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    out = cv2.VideoWriter(args.output, fourcc, args.fps, (args.width, args.height))
    if not out.isOpened():
        raise SystemExit(f"Could not open writer for {args.output}")

    total = args.seconds * args.fps
    rng = np.random.default_rng(7)

    for i in range(total):
        frame = np.full((args.height, args.width, 3), 30, dtype=np.uint8)
        noise = rng.integers(0, 10, size=(args.height, args.width, 3), dtype=np.uint8)
        frame = np.clip(frame.astype(np.int16) + noise, 0, 255).astype(np.uint8)

        t = i / max(total - 1, 1)
        cx = int(60 + (args.width - 120) * t)
        cy = args.height // 2
        cv2.rectangle(frame, (cx - 40, cy - 30), (cx + 40, cy + 30),
                      (240, 240, 240), -1)

        cx2 = args.width // 3
        cy2 = int(args.height // 2 + 80 * math.sin(t * 2 * math.pi))
        cv2.rectangle(frame, (cx2 - 25, cy2 - 25), (cx2 + 25, cy2 + 25),
                      (200, 200, 200), -1)
        out.write(frame)

    out.release()
    print(f"Wrote {args.output}  ({total} frames @ {args.fps} fps, "
          f"{os.path.getsize(args.output)/1024:.1f} KB)")


if __name__ == "__main__":
    main()

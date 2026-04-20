"""
pipeline/detect.py
Main detection script — runs YOLOv8m + ByteTrack on every clip in a folder,
feeds detections through ReIDTracker, and writes events via EventEmitter.
"""

import argparse
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

import cv2
from ultralytics import YOLO

# Sibling imports
sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import EventEmitter
from tracker import ReIDTracker


SUPPORTED_EXTENSIONS = {".mp4", ".avi", ".mov"}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Run YOLO person detection + tracking on CCTV clips"
    )
    parser.add_argument(
        "--clips",
        type=str,
        required=True,
        help="Path to folder containing video clips",
    )
    parser.add_argument(
        "--store_id",
        type=str,
        default="STORE_BLR_002",
        help="Identifier for the store being analysed",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="events.jsonl",
        help="Path to write the output JSONL events file",
    )
    return parser.parse_args()


def discover_clips(folder: str):
    """Return sorted list of video files in *folder*."""
    clips = []
    for fname in sorted(os.listdir(folder)):
        if Path(fname).suffix.lower() in SUPPORTED_EXTENSIONS:
            clips.append(os.path.join(folder, fname))
    return clips


def process_clip(
    clip_path: str,
    clip_index: int,
    total_clips: int,
    model: YOLO,
    tracker: ReIDTracker,
    emitter: EventEmitter,
    store_id: str,
):
    """Process one video file end-to-end."""
    filename = os.path.basename(clip_path)
    camera_id = Path(filename).stem  # e.g. "CAM 1"
    print(f"Processing clip {clip_index}/{total_clips}: {filename}")

    cap = cv2.VideoCapture(clip_path)
    if not cap.isOpened():
        print(f"  ⚠ Could not open {filename}, skipping.")
        return

    fps = cap.get(cv2.CAP_PROP_FPS)
    if fps <= 0:
        fps = 15.0
    frame_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    frame_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    clip_start_time = datetime.now(timezone.utc)
    frame_idx = 0

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        # Current virtual timestamp
        frame_time = clip_start_time + timedelta(seconds=frame_idx / fps)

        # Run YOLO tracking — classes=[0] = person only
        results = model.track(frame, persist=True, classes=[0], verbose=False)

        detections = []
        if results and results[0].boxes is not None and results[0].boxes.id is not None:
            boxes = results[0].boxes
            for i in range(len(boxes)):
                track_id = int(boxes.id[i].item())
                x1, y1, x2, y2 = boxes.xyxy[i].tolist()
                conf = float(boxes.conf[i].item())
                detections.append({
                    "track_id": track_id,
                    "bbox": (x1, y1, x2, y2),
                    "confidence": conf,
                })

        if detections:
            tracker.update(
                detections=detections,
                frame_time=frame_time,
                frame_width=frame_width,
                frame_height=frame_height,
                store_id=store_id,
                camera_id=camera_id,
                emitter=emitter,
            )

        frame_idx += 1
        if frame_idx % 500 == 0:
            pct = (frame_idx / total_frames * 100) if total_frames else 0
            print(f"  Frame {frame_idx}/{total_frames} ({pct:.0f}%)")

    cap.release()
    print(f"  Done — {frame_idx} frames processed for {filename}")


def main():
    args = parse_args()

    clips = discover_clips(args.clips)
    if not clips:
        print(f"No video files found in {args.clips}")
        sys.exit(1)

    print(f"Found {len(clips)} clip(s) in {args.clips}")
    print(f"Store ID : {args.store_id}")
    print(f"Output   : {args.output}")
    print("-" * 50)

    # Load YOLO model (auto-downloads yolov8m.pt on first run)
    model = YOLO("yolov8m.pt")

    tracker = ReIDTracker()
    emitter = EventEmitter(output_path=args.output)

    try:
        for idx, clip_path in enumerate(clips, start=1):
            process_clip(
                clip_path=clip_path,
                clip_index=idx,
                total_clips=len(clips),
                model=model,
                tracker=tracker,
                emitter=emitter,
                store_id=args.store_id,
            )
    finally:
        emitter.close()

    print("=" * 50)
    print(f"Pipeline complete. Total events emitted: {emitter.events_written}")


if __name__ == "__main__":
    main()

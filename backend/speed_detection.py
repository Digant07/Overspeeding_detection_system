from __future__ import annotations

"""
Accurate Speed Detection
========================
Two detection methods selectable at runtime:

METHOD 1 — Homography + trajectory (recommended, requires calibration)
  - Map every tracked vehicle's bottom-centre pixel to real-world metres
    using a perspective homography computed from 4 known road points.
  - Compute speed from the Euclidean distance covered over time.
  - Uses a Kalman-smoothed median over a sliding window to remove noise.

METHOD 2 — Two virtual lines (no calibration needed, less accurate)
  - Two horizontal lines are placed at 40 % and 60 % of frame height.
  - Time between a vehicle crossing each line → speed = distance / time.
  - Requires the real-world distance between those lines to be set correctly.

CALIBRATION (do once per camera install):
  python speed_detection.py --mode calibrate --video-path your_road.mp4
  Follow the on-screen prompts to click 4 road points, then measure their
  real-world (X, Y) positions in metres and paste into your config.
"""

import logging
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Deque, Dict, List, Optional, Tuple

import cv2
import numpy as np
from deep_sort_realtime.deepsort_tracker import DeepSort
from ultralytics import YOLO

# Add imports for database and processing
from database import get_vehicle_by_number, init_db, insert_violation, update_violation_email_sent
from anpr import extract_plate_number
from challan_generator import generate_challan_pdf
from email_service import build_violation_email_html, send_violation_email
from datetime import datetime
import os

logger = logging.getLogger(__name__)

BASE_DIR    = Path(__file__).resolve().parent
UPLOADS_DIR = BASE_DIR / "uploads"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
GENERATED_DIR = BASE_DIR / "generated_challans"
GENERATED_DIR.mkdir(parents=True, exist_ok=True)

# COCO vehicle class IDs: car=2, motorcycle=3, bus=5, truck=7
VEHICLE_CLASSES = {2, 3, 5, 7}
MIN_CONFIDENCE  = 0.45
MAX_SPEED_KMPH  = 250.0

# Minimum world-coordinate samples before we trust a speed reading
MIN_SAMPLES     = 6
# Window size for the rolling speed median
SPEED_WINDOW    = 10

def _check_gui_available() -> bool:
    """Return True only if OpenCV can open a real display window."""
    try:
        cv2.namedWindow("__gui_test__", cv2.WINDOW_NORMAL)
        cv2.destroyWindow("__gui_test__")
        return True
    except cv2.error:
        return False

GUI_AVAILABLE: bool = _check_gui_available()

# Add constants for violation processing
SPEED_LIMIT_KMPH = float(os.getenv("SPEED_LIMIT_KMPH", "60"))
VIOLATION_LOCATION = os.getenv("VIOLATION_LOCATION", "Demo Road, Demo City")

def calculate_fine(speed_kmph: float, limit_kmph: float) -> float:
    """Fixed challan fine amount."""
    return 500.0


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class ViolationEvent:
    track_id: int
    vehicle_frame_path: str
    video_clip_path: str
    speed_kmph: float
    timestamp_s: float


@dataclass
class TrackState:
    """Continuous per-track state for homography-based speed estimation."""
    # (timestamp_s, world_x_m, world_y_m) samples
    samples: List[Tuple[float, float, float]] = field(default_factory=list)
    # Rolling speed estimates (km/h)
    speed_estimates: List[float] = field(default_factory=list)
    # Current smoothed speed
    current_speed: float = 0.0
    violation_recorded: bool = False
    # Best snapshot frame taken at the moment of detected violation
    snapshot: Optional[np.ndarray] = None
    snapshot_frame_idx: int = 0


# ── Homography helpers ────────────────────────────────────────────────────────

def compute_homography(
    pixel_pts: np.ndarray,
    world_pts: np.ndarray,
) -> np.ndarray:
    """
    Compute a 3×3 homography from pixel coords → real-world ground-plane (m).

    pixel_pts: (N≥4, 2)  pixel (x, y)
    world_pts: (N≥4, 2)  real-world (X, Y) in metres
    """
    if len(pixel_pts) < 4 or len(world_pts) < 4:
        raise ValueError("Need at least 4 calibration point pairs.")

    H, status = cv2.findHomography(
        pixel_pts.astype(np.float32),
        world_pts.astype(np.float32),
        cv2.RANSAC, 5.0,
    )
    if H is None:
        raise ValueError(
            "Homography computation failed — calibration points may be "
            "collinear or too close together."
        )
    inliers = int(status.sum()) if status is not None else 0
    logger.info("Homography OK. Inliers: %d / %d", inliers, len(pixel_pts))
    return H


def pixel_to_world(px: float, py: float, H: np.ndarray) -> Tuple[float, float]:
    """Map a single pixel (px, py) to real-world (X, Y) in metres."""
    pt = np.array([[[px, py]]], dtype=np.float32)
    w  = cv2.perspectiveTransform(pt, H)
    return float(w[0, 0, 0]), float(w[0, 0, 1])


def _update_track_speed(state: TrackState, t: float, wx: float, wy: float) -> float:
    """
    Add a new world-coordinate sample, compute speed, and return the
    current smoothed speed estimate in km/h.
    """
    state.samples.append((t, wx, wy))

    # Keep only the last 40 samples to bound memory
    if len(state.samples) > 40:
        state.samples = state.samples[-40:]

    if len(state.samples) < MIN_SAMPLES:
        return 0.0

    # Compute speed across consecutive pairs in the last SPEED_WINDOW samples
    recent = state.samples[-SPEED_WINDOW:]
    speeds = []
    for i in range(1, len(recent)):
        t0, x0, y0 = recent[i - 1]
        t1, x1, y1 = recent[i]
        dt = t1 - t0
        if dt <= 0:
            continue
        dist_m = float(np.hypot(x1 - x0, y1 - y0))
        spd = (dist_m / dt) * 3.6
        if 0 < spd < MAX_SPEED_KMPH:
            speeds.append(spd)

    if not speeds:
        return state.current_speed

    # Instantaneous estimate = median of recent pairs
    instant = float(np.median(speeds))
    state.speed_estimates.append(instant)

    # Keep rolling buffer
    if len(state.speed_estimates) > 15:
        state.speed_estimates = state.speed_estimates[-15:]

    # Final smoothed speed = median of rolling buffer (robust to outliers)
    state.current_speed = float(np.median(state.speed_estimates))
    return state.current_speed


# ── Two-line fallback ─────────────────────────────────────────────────────────

def _two_line_update(
    state: dict,
    cy: float,
    ts: float,
    frame_idx: int,
    y1: int,
    y2: int,
    dist_m: float,
) -> Optional[float]:
    """
    Two-line speed-trap state machine.
    Returns speed (km/h) when line 2 is crossed, else None.
    """
    if state.get("done"):
        return None

    if not state.get("crossed_l1"):
        if cy >= y1:
            state["crossed_l1"] = True
            state["t1"] = ts
            state["frame_l1"] = frame_idx
        return None

    if state.get("t2") is None and cy >= y2:
        state["t2"] = ts
        state["done"] = True
        dt = state["t2"] - state["t1"]
        if dt <= 0:
            return None
        speed = (dist_m / dt) * 3.6
        return speed if 0 < speed < MAX_SPEED_KMPH else None

    return None


# ── Video helpers ─────────────────────────────────────────────────────────────

def _get_fps(cap: cv2.VideoCapture, label: str = "") -> float:
    fps = cap.get(cv2.CAP_PROP_FPS)

    # Windows cameras (MSMF) report FPS=0 until frames are read.
    # Try setting 30fps explicitly first.
    if fps <= 0 or fps > 120:
        cap.set(cv2.CAP_PROP_FPS, 30)
        fps = cap.get(cv2.CAP_PROP_FPS)

    # Warm up the camera by reading a few frames, then re-query FPS.
    if fps <= 0 or fps > 120:
        for _ in range(5):
            ret, _ = cap.read()
            if ret:
                break
        fps = cap.get(cv2.CAP_PROP_FPS)

    # Some cameras never report FPS via API — default to 30 safely.
    if fps <= 0 or fps > 120:
        logger.warning(
            "Cannot read FPS from '%s' (got %.1f). Defaulting to 30 fps.",
            label, fps,
        )
        fps = 30.0

    logger.info("FPS: %.2f  source: %s", fps, label)
    return fps


def _build_detections(results) -> list:
    detections = []
    for box in results.boxes:
        cls_id = int(box.cls[0])
        if cls_id not in VEHICLE_CLASSES:
            continue
        conf = float(box.conf[0])
        if conf < MIN_CONFIDENCE:
            continue
        x1, y1, x2, y2 = box.xyxy[0].tolist()
        detections.append(([x1, y1, x2 - x1, y2 - y1], conf, cls_id))
    return detections


def _cut_clip(src: Path, dst: Path, center_idx: int, fps: float,
              duration_s: float = 5.0) -> None:
    if not src.exists():
        return
    cap = cv2.VideoCapture(str(src))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    half  = int(duration_s * fps / 2)
    start = max(0, center_idx - half)
    end   = min(total - 1, center_idx + half)
    w     = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h     = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    out   = cv2.VideoWriter(str(dst), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    cap.set(cv2.CAP_PROP_POS_FRAMES, start)
    for _ in range(end - start + 1):
        ret, frame = cap.read()
        if not ret:
            break
        out.write(frame)
    cap.release()
    out.release()


def _write_buffer(frames: Deque, dst: Path, fps: float, w: int, h: int) -> None:
    if not frames:
        return
    out = cv2.VideoWriter(str(dst), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    try:
        for f in frames:
            out.write(f)
    finally:
        out.release()


def _annotate_violation(frame: np.ndarray, bbox: tuple, speed: float) -> np.ndarray:
    """Draw a red violation box + speed label on a frame copy."""
    ann = frame.copy()
    l, t, r, b = [int(v) for v in bbox]
    cv2.rectangle(ann, (l, t), (r, b), (0, 0, 255), 3)
    label = f"VIOLATION  {speed:.0f} km/h"
    (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.9, 2)
    ty = max(t - 12, th + 4)
    cv2.rectangle(ann, (l, ty - th - 4), (l + tw + 4, ty + 4), (0, 0, 255), -1)
    cv2.putText(ann, label, (l + 2, ty),
                cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
    return ann


# ── Calibration tool ──────────────────────────────────────────────────────────

def run_calibration_tool(video_path: str, num_points: int = 4) -> None:
    """
    Interactive calibration helper.
    Opens the first frame of the video and lets you click road reference points.
    Prints pixel coordinates to paste into your config.

    Run with:
        python speed_detection.py --mode calibrate --video-path road.mp4
    """
    cap = cv2.VideoCapture(video_path)
    ret, frame = cap.read()
    cap.release()
    if not ret:
        print("ERROR: Could not read video frame.")
        return

    clicked: list = []
    display = frame.copy()
    h, w = frame.shape[:2]
    cv2.putText(display, f"Click {num_points} road points with KNOWN real-world positions",
                (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)

    def on_click(event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN and len(clicked) < num_points:
            clicked.append((x, y))
            cv2.circle(display, (x, y), 8, (0, 255, 0), -1)
            cv2.putText(display, f"P{len(clicked)} ({x},{y})",
                        (x + 10, y - 10), cv2.FONT_HERSHEY_SIMPLEX,
                        0.6, (0, 255, 0), 2)
            cv2.imshow("Calibration", display)
            print(f"  Point {len(clicked)}: pixel=({x}, {y})")
            if len(clicked) == num_points:
                print(f"\nAll {num_points} points selected.")
                print("Now measure their real-world (X, Y) positions in metres")
                print("from a common origin (e.g. top-left road corner).\n")
                print("Paste into your code as pixel_calibration_pts and world_calibration_pts.")

    cv2.namedWindow("Calibration", cv2.WINDOW_NORMAL)
    cv2.resizeWindow("Calibration", min(w, 1280), min(h, 720))
    cv2.setMouseCallback("Calibration", on_click)
    cv2.imshow("Calibration", display)
    print(f"\nCalibration: click {num_points} points on the road.")
    print("Choose points whose real-world positions you can measure.")
    print("Good choices: lane markings, painted lines, road studs.\n")
    cv2.waitKey(0)
    cv2.destroyAllWindows()

    print("\nFinal pixel coordinates:")
    print("pixel_calibration_pts = np.array([")
    for px, py in clicked:
        print(f"    [{px}, {py}],")
    print("], dtype=np.float32)")
    print("\nworld_calibration_pts = np.array([")
    for i in range(len(clicked)):
        print(f"    [<X{i+1}>, <Y{i+1}>],   # metres from origin")
    print("], dtype=np.float32)")


# ── Main processing function ──────────────────────────────────────────────────

def process_video_and_detect_violations(
    video_path: str,
    speed_limit_kmph: float,
    distance_between_lines_m: float = 20.0,
    pixel_calibration_pts: Optional[np.ndarray] = None,
    world_calibration_pts: Optional[np.ndarray] = None,
) -> List[ViolationEvent]:
    """
    Process a pre-recorded video and return ViolationEvents.

    Args:
        video_path:               Path to the video file.
        speed_limit_kmph:         Vehicles above this speed trigger a violation.
        distance_between_lines_m: Distance between the two virtual lines (metres).
                                  Only used in two-line fallback mode.
        pixel_calibration_pts:    (N≥4, 2) pixel coords of known road points.
        world_calibration_pts:    (N≥4, 2) real-world (X,Y) in metres.
    """
    src = Path(video_path)
    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        raise FileNotFoundError(f"Cannot open video: {video_path}")

    fps    = _get_fps(cap, video_path)
    width  = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    line_y1 = int(height * 0.4)
    line_y2 = int(height * 0.6)

    # ── Choose method ─────────────────────────────────────────────────────────
    H: Optional[np.ndarray] = None
    use_homography = False
    if pixel_calibration_pts is not None and world_calibration_pts is not None:
        try:
            H = compute_homography(
                np.array(pixel_calibration_pts, np.float32),
                np.array(world_calibration_pts, np.float32),
            )
            use_homography = True
            logger.info("Speed method: HOMOGRAPHY (calibrated)")
        except ValueError as e:
            logger.warning("Homography failed (%s). Falling back to two-line.", e)

    if not use_homography:
        logger.info(
            "Speed method: TWO-LINE (line distance=%.1f m). "
            "For better accuracy run calibration first.", distance_between_lines_m
        )

    model   = YOLO("yolov8n.pt")
    tracker = DeepSort(max_age=60, n_init=3)

    hom_states:  Dict[int, TrackState] = {}
    line_states: Dict[int, dict]       = {}
    violations:  List[ViolationEvent]  = []
    ts_prefix = int(time.time())
    frame_idx = 0

    while True:
        ret, frame = cap.read()
        if not ret:
            break
        frame_idx += 1
        ts = frame_idx / fps

        results    = model(frame, verbose=False)[0]
        detections = _build_detections(results)
        tracks     = tracker.update_tracks(detections, frame=frame)

        for track in tracks:
            if not track.is_confirmed():
                continue

            tid = track.track_id
            l, t, r, b = track.to_ltrb()
            bx = (l + r) / 2.0   # bottom-centre x
            by = float(b)         # bottom-centre y (ground contact)
            cy = (t + b) / 2.0   # centre y (for two-line method)

            speed: Optional[float] = None

            # ── Homography method ─────────────────────────────────────────────
            if use_homography and H is not None:
                if tid not in hom_states:
                    hom_states[tid] = TrackState()
                st = hom_states[tid]

                if not st.violation_recorded:
                    wx, wy = pixel_to_world(bx, by, H)
                    spd = _update_track_speed(st, ts, wx, wy)
                    if spd > 0:
                        speed = spd
                        # Save earliest snapshot above the speed limit
                        if spd > speed_limit_kmph and st.snapshot is None:
                            st.snapshot = frame.copy()
                            st.snapshot_frame_idx = frame_idx

            # ── Two-line fallback ─────────────────────────────────────────────
            else:
                if tid not in line_states:
                    line_states[tid] = {
                        "crossed_l1": False, "t1": None, "t2": None,
                        "frame_l1": frame_idx, "done": False,
                    }
                speed = _two_line_update(
                    line_states[tid], cy, ts, frame_idx,
                    line_y1, line_y2, distance_between_lines_m,
                )

            # ── Record violation ──────────────────────────────────────────────
            if speed is not None and speed > speed_limit_kmph:
                already = (
                    hom_states[tid].violation_recorded
                    if use_homography and tid in hom_states
                    else line_states.get(tid, {}).get("done", False)
                )
                if not already:
                    if use_homography and tid in hom_states:
                        hom_states[tid].violation_recorded = True
                        snap     = hom_states[tid].snapshot or frame
                        snap_idx = hom_states[tid].snapshot_frame_idx or frame_idx
                    else:
                        snap     = frame
                        snap_idx = line_states[tid].get("frame_l1", frame_idx)

                    ann = _annotate_violation(snap, (l, t, r, b), speed)
                    frame_file = UPLOADS_DIR / f"violation_{ts_prefix}_{tid}.jpg"
                    cv2.imwrite(str(frame_file), ann)

                    clip_file = UPLOADS_DIR / f"violation_{ts_prefix}_{tid}.mp4"
                    _cut_clip(src, clip_file, snap_idx, fps)

                    violations.append(ViolationEvent(
                        track_id=tid,
                        vehicle_frame_path=str(frame_file),
                        video_clip_path=str(clip_file),
                        speed_kmph=round(speed, 2),
                        timestamp_s=round(ts, 3),
                    ))
                    logger.info(
                        "[VIOLATION] track=%s  speed=%.1f km/h  limit=%.1f  "
                        "method=%s  frame=%d",
                        tid, speed, speed_limit_kmph,
                        "homography" if use_homography else "two-line", frame_idx,
                    )

        # Draw guide lines in two-line mode
        if not use_homography:
            cv2.line(frame, (0, line_y1), (width, line_y1), (255, 100, 0), 2)
            cv2.putText(frame, "Line 1", (5, line_y1 - 5),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 100, 0), 1)
            cv2.line(frame, (0, line_y2), (width, line_y2), (255, 100, 0), 2)
            cv2.putText(frame, "Line 2", (5, line_y2 - 5),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 100, 0), 1)

    cap.release()
    logger.info("Video processing complete. %d violation(s) found.", len(violations))
    return violations


# ── Live camera stream ────────────────────────────────────────────────────────

def process_camera_stream(
    camera_index: int = 1,
    camera_url: Optional[str] = None,
    speed_limit_kmph: float = 60.0,
    distance_between_lines_m: float = 20.0,
    pixel_calibration_pts: Optional[np.ndarray] = None,
    world_calibration_pts: Optional[np.ndarray] = None,
    max_frames: Optional[int] = None,
) -> List[ViolationEvent]:
    """
    Run real-time overspeed detection on a camera stream.

    Architecture:
      - Main thread  : reads frames from camera + runs imshow/waitKey
                       (Windows requires GUI calls on the main thread)
      - Worker thread: runs YOLO + DeepSORT + speed logic on latest frame

    Press 'q' or ESC to quit.
    """
    import threading

    # Initialize database
    init_db()

    # ── Open camera ───────────────────────────────────────────────────────────
    if camera_url:
        # IP camera / DroidCam WiFi stream
        logger.info("Connecting to IP camera: %s", camera_url)
        cap = cv2.VideoCapture(camera_url)
        if not cap.isOpened():
            raise RuntimeError(
                f"Cannot open camera URL: {camera_url}\n"
                "  - Make sure DroidCam is running on your phone\n"
                "  - Phone and PC must be on the same WiFi network\n"
                "  - Default DroidCam URL: http://<PHONE_IP>:4747/video"
            )
        logger.info("IP camera connected: %s", camera_url)
    else:
        # Try backends in order of reliability on Windows.
        # DirectShow (DSHOW) is most reliable for USB / built-in webcams;
        # MSMF often reports "opened" but then fails to deliver frames.
        backends = [
            ("DSHOW", cv2.CAP_DSHOW),
            ("MSMF",  cv2.CAP_MSMF),
            ("ANY",   cv2.CAP_ANY),
        ]
        cap = None
        for backend_name, backend_id in backends:
            logger.info("Trying camera %d with %s backend ...", camera_index, backend_name)
            test_cap = cv2.VideoCapture(camera_index, backend_id)
            if not test_cap.isOpened():
                logger.info("  %s: camera did not open.", backend_name)
                test_cap.release()
                continue
            # Verify we can actually read a frame (not just "open")
            frame_ok = False
            for _ in range(10):
                ret, _ = test_cap.read()
                if ret:
                    frame_ok = True
                    break
                time.sleep(0.1)
            if frame_ok:
                logger.info("  %s: frame read OK — using this backend.", backend_name)
                cap = test_cap
                break
            else:
                logger.info("  %s: opened but cannot read frames — skipping.", backend_name)
                test_cap.release()

        if cap is None:
            raise RuntimeError(
                f"Cannot open camera index {camera_index}.\n"
                "  1. Close any app using the camera (Teams, Zoom, Camera app)\n"
                "  2. Windows Settings -> Privacy -> Camera -> Allow apps\n"
                "  3. Try --camera-index 0\n"
                "  4. Use DroidCam WiFi: --camera-url http://<PHONE_IP>:4747/video\n"
                "  5. Use video mode: --mode video --video-path your_video.mp4"
            )

        cap.set(cv2.CAP_PROP_FRAME_WIDTH,  1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        cap.set(cv2.CAP_PROP_FPS, 30)
        logger.info("Camera %d opened successfully", camera_index)

    fps    = _get_fps(cap, f"camera:{camera_index}")
    width  = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    line_y1 = int(height * 0.4)
    line_y2 = int(height * 0.6)

    # ── Homography ────────────────────────────────────────────────────────────
    H: Optional[np.ndarray] = None
    use_homography = False
    if pixel_calibration_pts is not None and world_calibration_pts is not None:
        try:
            H = compute_homography(
                np.array(pixel_calibration_pts, np.float32),
                np.array(world_calibration_pts, np.float32),
            )
            use_homography = True
        except ValueError as e:
            logger.warning("Homography failed: %s. Using two-line.", e)

    # ── Models ────────────────────────────────────────────────────────────────
    model   = YOLO("yolov8n.pt")
    tracker = DeepSort(max_age=60, n_init=3)

    buf_size     = int(5.0 * fps)
    frame_buffer: Deque = deque(maxlen=buf_size)

    hom_states:  Dict[int, TrackState] = {}
    line_states: Dict[int, dict]       = {}
    violations:  List[ViolationEvent]  = []
    ts_prefix  = int(time.time())
    frame_idx  = 0

    # ── Shared state between threads ──────────────────────────────────────────
    # latest_display holds the most recently annotated frame for the GUI thread
    latest_display: dict = {"frame": None}
    display_lock = threading.Lock()
    stop_event   = threading.Event()

    global GUI_AVAILABLE

    # ── Worker thread: YOLO + tracking + speed logic ──────────────────────────
    def inference_worker():
        nonlocal frame_idx, ts_prefix

        # ── Camera warm-up: retry initial reads (MSMF on Windows often
        #    fails the first few frames while the sensor is starting up) ───
        WARMUP_RETRIES = 30
        warmed_up = False
        for attempt in range(WARMUP_RETRIES):
            if stop_event.is_set():
                return
            ret, raw_frame = cap.read()
            if ret:
                warmed_up = True
                break
            logger.debug("Camera warm-up: frame not ready (attempt %d/%d)",
                         attempt + 1, WARMUP_RETRIES)
            time.sleep(0.15)

        if not warmed_up:
            logger.error("Camera failed to deliver any frame after %d warm-up attempts.",
                         WARMUP_RETRIES)
            stop_event.set()
            return

        # Process the first successfully-read frame
        consecutive_failures = 0
        MAX_CONSECUTIVE_FAILURES = 15  # tolerate brief frame drops

        def _handle_frame(raw_frame):
            """Process a single frame (called for warm-up frame + loop)."""
            pass  # placeholder; actual processing happens in the loop below

        # Push the warm-up frame back through normal processing
        # by entering the loop with it already available
        first_frame = raw_frame

        while not stop_event.is_set():
            if first_frame is not None:
                raw_frame = first_frame
                first_frame = None
            else:
                ret, raw_frame = cap.read()
                if not ret:
                    consecutive_failures += 1
                    if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                        logger.warning("Camera returned no frame %d times in a row. Stopping.",
                                       MAX_CONSECUTIVE_FAILURES)
                        stop_event.set()
                        break
                    time.sleep(0.05)
                    continue
                consecutive_failures = 0

            frame_idx += 1
            if max_frames is not None and frame_idx > max_frames:
                stop_event.set()
                break

            frame_buffer.append(raw_frame.copy())
            ts    = frame_idx / fps
            frame = raw_frame.copy()

            results    = model(frame, verbose=False)[0]
            detections = _build_detections(results)
            tracks     = tracker.update_tracks(detections, frame=frame)

            for track in tracks:
                if not track.is_confirmed():
                    continue

                tid = track.track_id
                l, t, r, b = track.to_ltrb()
                bx = (l + r) / 2.0
                by = float(b)
                cy = (t + b) / 2.0
                speed: Optional[float] = None

                if use_homography and H is not None:
                    if tid not in hom_states:
                        hom_states[tid] = TrackState()
                    st = hom_states[tid]
                    if not st.violation_recorded:
                        wx, wy = pixel_to_world(bx, by, H)
                        spd = _update_track_speed(st, ts, wx, wy)
                        if spd > 0:
                            speed = spd
                            if spd > speed_limit_kmph and st.snapshot is None:
                                st.snapshot = frame.copy()
                                st.snapshot_frame_idx = frame_idx
                else:
                    if tid not in line_states:
                        line_states[tid] = {
                            "crossed_l1": False, "t1": None, "t2": None,
                            "frame_l1": frame_idx, "done": False,
                        }
                    speed = _two_line_update(
                        line_states[tid], cy, ts, frame_idx,
                        line_y1, line_y2, distance_between_lines_m,
                    )

                box_color = (0, 255, 0)

                if speed is not None and speed > speed_limit_kmph:
                    already = (
                        hom_states[tid].violation_recorded
                        if use_homography and tid in hom_states else False
                    )
                    if not already:
                        box_color = (0, 0, 255)
                        if use_homography and tid in hom_states:
                            hom_states[tid].violation_recorded = True

                        ann = _annotate_violation(frame.copy(), (l, t, r, b), speed)
                        frame_file = UPLOADS_DIR / f"live_{ts_prefix}_{tid}.jpg"
                        cv2.imwrite(str(frame_file), ann)

                        clip_file = UPLOADS_DIR / f"live_{ts_prefix}_{tid}.mp4"
                        _write_buffer(frame_buffer, clip_file, fps, width, height)

                        violations.append(ViolationEvent(
                            track_id=tid,
                            vehicle_frame_path=str(frame_file),
                            video_clip_path=str(clip_file),
                            speed_kmph=round(speed, 2),
                            timestamp_s=round(ts, 3),
                        ))
                        logger.info(
                            "[LIVE VIOLATION] track=%s speed=%.1f km/h frame=%d",
                            tid, speed, frame_idx,
                        )

                        # Process violation: extract plate, get vehicle, generate challan, insert to DB, send email
                        try:
                            plate_number = extract_plate_number(str(frame_file)) or "UNKNOWN"
                            logger.info("ANPR result for track %s: %s", tid, plate_number)

                            vehicle = get_vehicle_by_number(plate_number)
                            if not vehicle:
                                vehicle = {
                                    "vehicle_number": plate_number,
                                    "owner_name": "Unknown Owner",
                                    "email": "",
                                    "phone": "",
                                    "address": "Unknown",
                                    "vehicle_type": "Unknown",
                                }

                            challan_id = datetime.utcnow().strftime("%Y%m%d%H%M%S%f") + f"_{tid}"
                            timestamp = datetime.utcnow().isoformat()
                            fine_amount = calculate_fine(speed, speed_limit_kmph)

                            violation_record = {
                                "challan_id": challan_id,
                                "vehicle_number": vehicle["vehicle_number"],
                                "speed_kmph": speed,
                                "speed_limit_kmph": speed_limit_kmph,
                                "location": VIOLATION_LOCATION,
                                "fine_amount": fine_amount,
                                "timestamp": timestamp,
                                "image_path": str(frame_file),
                                "video_path": str(clip_file),
                                "pdf_path": None,
                                "email_sent": False,
                            }

                            # Generate PDF challan
                            challan_info = generate_challan_pdf(vehicle, violation_record)
                            violation_record["pdf_path"] = challan_info["pdf_path"]

                            # Persist to DB
                            insert_violation(violation_record)
                            logger.info("Inserted live violation record challan_id=%s", challan_id)

                            # Send email if we have a real email
                            if vehicle.get("email") and "@" in vehicle["email"]:
                                html_body = build_violation_email_html(
                                    vehicle,
                                    violation_record,
                                    challan_info["payment_link"],
                                )
                                attachments = [
                                    str(frame_file),
                                    challan_info["pdf_path"],
                                ]
                                try:
                                    send_violation_email(
                                        to_email=vehicle["email"],
                                        subject=f"Traffic Violation Notice – Challan {challan_id}",
                                        html_body=html_body,
                                        attachments=attachments,
                                    )
                                    update_violation_email_sent(challan_id)
                                    logger.info("Email sent to %s for challan %s", vehicle["email"], challan_id)
                                except Exception as mail_exc:
                                    logger.warning("Email failed for challan %s: %s", challan_id, mail_exc)

                        except Exception as inner_exc:
                            logger.exception("Failed to process live violation for track %s: %s", tid, inner_exc)

                cv2.rectangle(frame, (int(l), int(t)), (int(r), int(b)), box_color, 2)
                cv2.putText(frame, f"ID:{tid}",
                            (int(l), int(t) - 6),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, box_color, 1, cv2.LINE_AA)
                if speed is not None and speed > 0:
                    cv2.putText(frame, f"{speed:.1f} km/h",
                                (int(l), int(b) + 17),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.52, box_color, 1, cv2.LINE_AA)

            # Draw guide lines
            if not use_homography:
                cv2.line(frame, (0, line_y1), (width, line_y1), (255, 100, 0), 2)
                cv2.putText(frame, "L1", (5, line_y1 - 4),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 100, 0), 1)
                cv2.line(frame, (0, line_y2), (width, line_y2), (255, 100, 0), 2)
                cv2.putText(frame, "L2", (5, line_y2 - 4),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 100, 0), 1)

            method_tag = "Homography" if use_homography else "Two-Line"
            cv2.putText(
                frame,
                f"Limit: {speed_limit_kmph:.0f} km/h  |  "
                f"Violations: {len(violations)}  |  {method_tag}",
                (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 255, 255), 2, cv2.LINE_AA,
            )

            with display_lock:
                latest_display["frame"] = frame

    # ── Start worker thread ───────────────────────────────────────────────────
    worker = threading.Thread(target=inference_worker, daemon=True)
    worker.start()

    # ── Main thread: GUI only (imshow MUST run on main thread on Windows) ─────
    WIN_NAME = "Overspeed Detection"
    if GUI_AVAILABLE:
        try:
            cv2.namedWindow(WIN_NAME, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(WIN_NAME, min(width, 1280), min(height, 720))
        except cv2.error:
            GUI_AVAILABLE = False
            logger.warning("GUI unavailable — running headless.")

    try:
        while not stop_event.is_set():
            if GUI_AVAILABLE:
                with display_lock:
                    display_frame = latest_display["frame"]

                if display_frame is not None:
                    try:
                        cv2.imshow(WIN_NAME, display_frame)
                    except cv2.error as e:
                        logger.warning("imshow error: %s", e)
                        GUI_AVAILABLE = False

                # waitKey on main thread pumps the Windows message queue
                key = cv2.waitKey(30) & 0xFF
                if key == ord("q") or key == 27:
                    stop_event.set()
                    break
            else:
                # Headless — just wait for the worker to finish
                worker.join(timeout=1.0)
                if not worker.is_alive():
                    break

    finally:
        stop_event.set()
        worker.join(timeout=5.0)
        cap.release()
        if GUI_AVAILABLE:
            try:
                cv2.destroyAllWindows()
            except cv2.error:
                pass

    logger.info("Camera session ended. %d violation(s) recorded.", len(violations))
    return violations

# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(message)s")

    parser = argparse.ArgumentParser(description="Overspeed Vehicle Detection")
    parser.add_argument("--mode", choices=["video", "camera", "calibrate"],
                        default="camera")
    parser.add_argument("--video-path",    type=str,   default=None)
    parser.add_argument("--camera-index",  type=int,   default=0,
                        help="Camera device index (default 0)")
    parser.add_argument("--camera-url",    type=str,   default=None,
                        help="IP camera or DroidCam URL e.g. http://192.168.1.5:4747/video")
    parser.add_argument("--speed-limit",   type=float, default=60.0,
                        help="Speed limit in km/h")
    parser.add_argument("--line-distance", type=float, default=20.0,
                        help="Real-world distance between the two lines (metres). "
                             "Only used in two-line mode.")
    parser.add_argument("--max-frames",    type=int,   default=None)
    args = parser.parse_args()

    if args.mode == "calibrate":
        if not args.video_path:
            raise ValueError("--video-path required for calibration.")
        run_calibration_tool(args.video_path)

    elif args.mode == "video":
        if not args.video_path:
            raise ValueError("--video-path required.")

        # ── PASTE YOUR CALIBRATION HERE (leave None for two-line fallback) ──
        #
        # pixel_pts = np.array([
        #     [310, 275],   # top-left lane corner pixel
        #     [650, 275],   # top-right lane corner pixel  (3.5 m lane width)
        #     [720, 420],   # bottom-right pixel            (20 m down the road)
        #     [210, 420],   # bottom-left pixel
        # ], dtype=np.float32)
        #
        # world_pts = np.array([
        #     [0.0,  0.0],
        #     [3.5,  0.0],
        #     [3.5, 20.0],
        #     [0.0, 20.0],
        # ], dtype=np.float32)
        #
        pixel_pts = None
        world_pts = None
        # ─────────────────────────────────────────────────────────────────────

        events = process_video_and_detect_violations(
            args.video_path, args.speed_limit, args.line_distance,
            pixel_calibration_pts=pixel_pts,
            world_calibration_pts=world_pts,
        )
        print(f"\n{'='*55}")
        print(f"Total violations: {len(events)}")
        for e in events:
            print(f"  track={e.track_id} | {e.speed_kmph:.1f} km/h | "
                  f"t={e.timestamp_s}s\n"
                  f"    img={e.vehicle_frame_path}\n"
                  f"    clip={e.video_clip_path}")

    else:  # camera
        events = process_camera_stream(
            camera_index=args.camera_index,
            camera_url=args.camera_url,
            speed_limit_kmph=args.speed_limit,
            distance_between_lines_m=args.line_distance,
            max_frames=args.max_frames,
        )
        print(f"\nTotal violations: {len(events)}")
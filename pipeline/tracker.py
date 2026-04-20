"""
pipeline/tracker.py
ReIDTracker — manages visitor sessions across frames, emits lifecycle
events (ENTRY, EXIT, REENTRY, ZONE_*, BILLING_QUEUE_*).
"""

import secrets
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional

# ---------------------------------------------------------------------------
# Configurable thresholds
# ---------------------------------------------------------------------------
ENTRY_LINE_Y = 0.45          # Normalised Y where exit is detected (bottom→top)
ZONE_DWELL_INTERVAL_S = 30   # Seconds between consecutive ZONE_DWELL emits
REENTRY_GATE_S = 45          # Seconds within which a reappearance counts as re-entry
STAFF_ASPECT_MIN = 2.8       # min height/width to begin staff heuristic
STAFF_WALL_X_MARGIN = 0.10   # % of frame width considered "near wall"
STAFF_CONSECUTIVE_FRAMES = 5 # frames near wall before flagging staff

# ---------------------------------------------------------------------------
# Zone mapping — Y normalised to [0, 1]
# ---------------------------------------------------------------------------
def _zone_from_y(norm_y: float) -> str:
    if norm_y < 0.3:
        return "ENTRY_ZONE"
    if norm_y <= 0.6:
        return "MAIN_FLOOR"
    return "BILLING_AREA"


class ReIDTracker:
    """
    Keeps per-track state and emits high-level events via an EventEmitter.
    """

    def __init__(self):
        # track_id → session dict
        self.active_sessions: Dict[int, dict] = {}
        # visitor_id → exit timestamp  (for re-entry detection)
        self.exited_visitors: Dict[str, datetime] = {}
        # track_id → consecutive "near wall" frame count  (staff heuristic)
        self._wall_streak: Dict[int, int] = {}

    # ------------------------------------------------------------------
    def _new_visitor_id(self) -> str:
        return "VIS_" + secrets.token_hex(3)  # 6 hex chars

    # ------------------------------------------------------------------
    def update(
        self,
        detections: List[dict],
        frame_time: datetime,
        frame_width: int,
        frame_height: int,
        store_id: str,
        camera_id: str,
        emitter,
    ) -> None:
        """
        Process one frame's worth of detections.

        Each detection dict must contain:
            track_id (int), bbox (x1, y1, x2, y2), confidence (float)
        """
        seen_track_ids = set()

        for det in detections:
            track_id = det["track_id"]
            x1, y1, x2, y2 = det["bbox"]
            confidence = det["confidence"]
            center_x = (x1 + x2) / 2.0
            center_y = (y1 + y2) / 2.0
            bbox_w = x2 - x1
            bbox_h = y2 - y1
            norm_y = center_y / frame_height if frame_height else 0.5
            norm_x = center_x / frame_width if frame_width else 0.5

            seen_track_ids.add(track_id)

            # --- Staff heuristic ------------------------------------------
            aspect = bbox_h / bbox_w if bbox_w > 0 else 0
            near_wall = norm_x < STAFF_WALL_X_MARGIN or norm_x > (1 - STAFF_WALL_X_MARGIN)
            if aspect >= STAFF_ASPECT_MIN and near_wall:
                self._wall_streak[track_id] = self._wall_streak.get(track_id, 0) + 1
            else:
                self._wall_streak[track_id] = 0
            is_staff = self._wall_streak.get(track_id, 0) >= STAFF_CONSECUTIVE_FRAMES

            # --- New track ------------------------------------------------
            if track_id not in self.active_sessions:
                visitor_id = self._new_visitor_id()

                # Check if this could be a re-entry
                reentry = False
                for vid, exit_ts in list(self.exited_visitors.items()):
                    elapsed = (frame_time - exit_ts).total_seconds()
                    if 0 < elapsed < REENTRY_GATE_S:
                        visitor_id = vid
                        reentry = True
                        del self.exited_visitors[vid]
                        break

                session = {
                    "visitor_id": visitor_id,
                    "seq": 1,
                    "last_zone": None,
                    "zone_entry_time": frame_time,
                    "last_y_norm": norm_y,
                    "exited": False,
                    "is_staff": is_staff,
                    "billing_joined": False,
                }
                self.active_sessions[track_id] = session

                event_type = "REENTRY" if reentry else "ENTRY"
                emitter.emit(
                    store_id=store_id,
                    camera_id=camera_id,
                    visitor_id=visitor_id,
                    event_type=event_type,
                    timestamp=frame_time,
                    zone_id=_zone_from_y(norm_y),
                    confidence=confidence,
                    is_staff=is_staff,
                    session_seq=session["seq"],
                )
                session["seq"] += 1
                session["last_zone"] = _zone_from_y(norm_y)
                continue

            # --- Existing track -------------------------------------------
            session = self.active_sessions[track_id]
            session["is_staff"] = session["is_staff"] or is_staff
            visitor_id = session["visitor_id"]

            # Exit detection: centre Y crosses ENTRY_LINE from below to above
            if session["last_y_norm"] >= ENTRY_LINE_Y and norm_y < ENTRY_LINE_Y and not session["exited"]:
                session["exited"] = True
                self.exited_visitors[visitor_id] = frame_time
                emitter.emit(
                    store_id=store_id,
                    camera_id=camera_id,
                    visitor_id=visitor_id,
                    event_type="EXIT",
                    timestamp=frame_time,
                    zone_id=session["last_zone"],
                    confidence=confidence,
                    is_staff=session["is_staff"],
                    session_seq=session["seq"],
                )
                session["seq"] += 1
                session["last_y_norm"] = norm_y
                continue

            # Zone tracking
            current_zone = _zone_from_y(norm_y)
            if session["last_zone"] is not None and current_zone != session["last_zone"]:
                # ZONE_EXIT for old zone
                emitter.emit(
                    store_id=store_id,
                    camera_id=camera_id,
                    visitor_id=visitor_id,
                    event_type="ZONE_EXIT",
                    timestamp=frame_time,
                    zone_id=session["last_zone"],
                    confidence=confidence,
                    is_staff=session["is_staff"],
                    session_seq=session["seq"],
                )
                session["seq"] += 1

                # ZONE_ENTER for new zone
                emitter.emit(
                    store_id=store_id,
                    camera_id=camera_id,
                    visitor_id=visitor_id,
                    event_type="ZONE_ENTER",
                    timestamp=frame_time,
                    zone_id=current_zone,
                    confidence=confidence,
                    is_staff=session["is_staff"],
                    session_seq=session["seq"],
                )
                session["seq"] += 1
                session["last_zone"] = current_zone
                session["zone_entry_time"] = frame_time

            # Dwell check — every ZONE_DWELL_INTERVAL_S seconds
            zone_elapsed = (frame_time - session["zone_entry_time"]).total_seconds()
            if zone_elapsed >= ZONE_DWELL_INTERVAL_S:
                emitter.emit(
                    store_id=store_id,
                    camera_id=camera_id,
                    visitor_id=visitor_id,
                    event_type="ZONE_DWELL",
                    timestamp=frame_time,
                    zone_id=current_zone,
                    dwell_ms=int(zone_elapsed * 1000),
                    confidence=confidence,
                    is_staff=session["is_staff"],
                    session_seq=session["seq"],
                )
                session["seq"] += 1
                session["zone_entry_time"] = frame_time  # reset for next interval

            # Billing queue join
            if current_zone == "BILLING_AREA" and not session.get("billing_joined"):
                emitter.emit(
                    store_id=store_id,
                    camera_id=camera_id,
                    visitor_id=visitor_id,
                    event_type="BILLING_QUEUE_JOIN",
                    timestamp=frame_time,
                    zone_id="BILLING_AREA",
                    confidence=confidence,
                    is_staff=session["is_staff"],
                    queue_depth=len([
                        s for s in self.active_sessions.values()
                        if s.get("last_zone") == "BILLING_AREA" and not s["exited"]
                    ]),
                    session_seq=session["seq"],
                )
                session["seq"] += 1
                session["billing_joined"] = True

            session["last_y_norm"] = norm_y

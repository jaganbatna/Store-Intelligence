"""
pipeline/emit.py
Structured event emitter — writes one JSON line per detection event to a
.jsonl file.  Every field is persisted unconditionally; confidence is NEVER
suppressed even when very low.
"""

import json
import uuid
from datetime import datetime, timezone
from typing import Optional


class EventEmitter:
    """
    Append-only JSONL writer for store-intelligence detection events.

    Usage
    -----
    >>> emitter = EventEmitter("events.jsonl")
    >>> emitter.emit(store_id="S1", camera_id="CAM1", visitor_id="VIS_a1b2c3",
    ...             event_type="ENTRY", confidence=0.92)
    >>> emitter.close()
    """

    VALID_EVENT_TYPES = frozenset({
        "ENTRY",
        "EXIT",
        "ZONE_ENTER",
        "ZONE_EXIT",
        "ZONE_DWELL",
        "BILLING_QUEUE_JOIN",
        "BILLING_QUEUE_ABANDON",
        "REENTRY",
    })

    def __init__(self, output_path: str = "events.jsonl"):
        self.output_path = output_path
        self._file = open(output_path, "a", encoding="utf-8")
        self._events_written = 0

    # ------------------------------------------------------------------
    def emit(
        self,
        store_id: str,
        camera_id: str,
        visitor_id: str,
        event_type: str,
        timestamp: Optional[datetime] = None,
        zone_id: Optional[str] = None,
        dwell_ms: int = 0,
        is_staff: bool = False,
        confidence: float = 1.0,
        queue_depth: Optional[int] = None,
        sku_zone: Optional[str] = None,
        session_seq: int = 0,
    ) -> dict:
        """
        Build, persist, and return one event.

        Parameters
        ----------
        confidence : float
            Written as-is — never suppressed even when < 0.1.
        session_seq : int
            1-based ordinal position inside the visitor session.

        Returns
        -------
        dict   The full event dict that was written to disk.
        """
        if event_type not in self.VALID_EVENT_TYPES:
            raise ValueError(
                f"Unknown event_type '{event_type}'. "
                f"Must be one of {sorted(self.VALID_EVENT_TYPES)}."
            )

        if timestamp is None:
            timestamp = datetime.now(timezone.utc)

        event = {
            "event_id": str(uuid.uuid4()),
            "store_id": store_id,
            "camera_id": camera_id,
            "visitor_id": visitor_id,
            "event_type": event_type,
            "timestamp": timestamp.isoformat(),
            "zone_id": zone_id,
            "dwell_ms": int(dwell_ms),
            "is_staff": bool(is_staff),
            "confidence": float(confidence),
            "metadata": {
                "queue_depth": queue_depth,
                "sku_zone": sku_zone,
                "session_seq": int(session_seq),
            },
        }

        self._file.write(json.dumps(event) + "\n")
        self._file.flush()
        self._events_written += 1
        return event

    # ------------------------------------------------------------------
    @property
    def events_written(self) -> int:
        return self._events_written

    def close(self):
        """Flush and close the underlying file handle."""
        if not self._file.closed:
            self._file.flush()
            self._file.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

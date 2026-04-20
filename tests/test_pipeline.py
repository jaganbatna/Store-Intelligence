"""
tests/test_pipeline.py
Pytest tests for the CCTV detection pipeline event emitter.

Tests: valid schema, unique event_ids, low-confidence passthrough,
is_staff flag, session_seq increments, REENTRY event type.
"""

import json
import os
import sys

import pytest

# Ensure pipeline package is importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))

from emit import EventEmitter


@pytest.fixture
def emitter(tmp_path):
    """Create an EventEmitter writing to a temp file."""
    path = str(tmp_path / "test_events.jsonl")
    em = EventEmitter(output_path=path)
    yield em
    em.close()


def _read_events(emitter: EventEmitter):
    """Read all events from the emitter's output file."""
    emitter._file.flush()
    with open(emitter.output_path, "r") as f:
        return [json.loads(line) for line in f if line.strip()]


# ──────────────────────────────────────────────────────────────────────
# 1. Valid schema
# ──────────────────────────────────────────────────────────────────────
def test_event_schema_valid(emitter):
    """Emit one ENTRY event and verify all required fields are present."""
    event = emitter.emit(
        store_id="STORE_TEST",
        camera_id="CAM_1",
        visitor_id="VIS_aabbcc",
        event_type="ENTRY",
        confidence=0.95,
        session_seq=1,
    )

    required_keys = {
        "event_id", "store_id", "camera_id", "visitor_id",
        "event_type", "timestamp", "zone_id", "dwell_ms",
        "is_staff", "confidence", "metadata",
    }
    assert required_keys.issubset(event.keys())

    meta_keys = {"queue_depth", "sku_zone", "session_seq"}
    assert meta_keys.issubset(event["metadata"].keys())


# ──────────────────────────────────────────────────────────────────────
# 2. Unique event IDs
# ──────────────────────────────────────────────────────────────────────
def test_event_ids_are_unique(emitter):
    """Emit 100 events and assert all event_ids are different."""
    ids = set()
    for i in range(100):
        ev = emitter.emit(
            store_id="STORE_TEST",
            camera_id="CAM_1",
            visitor_id=f"VIS_{i:06x}",
            event_type="ENTRY",
            confidence=0.9,
            session_seq=1,
        )
        ids.add(ev["event_id"])
    assert len(ids) == 100


# ──────────────────────────────────────────────────────────────────────
# 3. Low confidence NOT suppressed
# ──────────────────────────────────────────────────────────────────────
def test_low_confidence_not_suppressed(emitter):
    """Emit event with confidence=0.05 — must appear in output file."""
    emitter.emit(
        store_id="STORE_TEST",
        camera_id="CAM_1",
        visitor_id="VIS_lowconf",
        event_type="ENTRY",
        confidence=0.05,
        session_seq=1,
    )
    events = _read_events(emitter)
    assert len(events) == 1
    assert events[0]["confidence"] == 0.05


# ──────────────────────────────────────────────────────────────────────
# 4. is_staff flag
# ──────────────────────────────────────────────────────────────────────
def test_is_staff_flag(emitter):
    """Emit event with is_staff=True and verify it's stored correctly."""
    event = emitter.emit(
        store_id="STORE_TEST",
        camera_id="CAM_1",
        visitor_id="VIS_staff1",
        event_type="ENTRY",
        is_staff=True,
        confidence=0.88,
        session_seq=1,
    )
    assert event["is_staff"] is True

    events = _read_events(emitter)
    assert events[0]["is_staff"] is True


# ──────────────────────────────────────────────────────────────────────
# 5. session_seq increments
# ──────────────────────────────────────────────────────────────────────
def test_session_seq_increments(emitter):
    """Emit 3 events for the same visitor; check session_seq 1, 2, 3."""
    for seq in [1, 2, 3]:
        emitter.emit(
            store_id="STORE_TEST",
            camera_id="CAM_1",
            visitor_id="VIS_seq123",
            event_type="ZONE_ENTER",
            zone_id="MAIN_FLOOR",
            confidence=0.9,
            session_seq=seq,
        )

    events = _read_events(emitter)
    seqs = [e["metadata"]["session_seq"] for e in events]
    assert seqs == [1, 2, 3]


# ──────────────────────────────────────────────────────────────────────
# 6. REENTRY event type
# ──────────────────────────────────────────────────────────────────────
def test_reentry_event_type(emitter):
    """Emit EXIT then REENTRY for the same visitor_id."""
    emitter.emit(
        store_id="STORE_TEST",
        camera_id="CAM_1",
        visitor_id="VIS_reenter",
        event_type="EXIT",
        confidence=0.85,
        session_seq=1,
    )
    event = emitter.emit(
        store_id="STORE_TEST",
        camera_id="CAM_1",
        visitor_id="VIS_reenter",
        event_type="REENTRY",
        confidence=0.80,
        session_seq=2,
    )
    assert event["event_type"] == "REENTRY"

    events = _read_events(emitter)
    types = [e["event_type"] for e in events]
    assert types == ["EXIT", "REENTRY"]

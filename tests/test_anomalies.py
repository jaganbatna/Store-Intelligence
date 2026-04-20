"""
tests/test_anomalies.py
Pytest tests for anomaly detection logic.

Seeds the DB with controlled events to trigger each anomaly type
deterministically.  Uses in-memory SQLite with reset_db() for isolation.
"""

import json
import os
import uuid
from datetime import datetime, timezone, timedelta

import pytest
from fastapi.testclient import TestClient

# Force in-memory DB — must be set BEFORE importing app
os.environ["SI_DB_PATH"] = ":memory:"

import app.db as db_mod
db_mod.DB_PATH = ":memory:"

from app.main import app
from app.db import reset_db

client = TestClient(app)


@pytest.fixture(autouse=True)
def _isolate_db():
    """Reset the in-memory DB before each test."""
    reset_db()
    yield
    reset_db()


def _make_event(
    event_type="ENTRY",
    store_id="STORE_ANOM",
    visitor_id=None,
    zone_id=None,
    queue_depth=None,
    timestamp=None,
    is_staff=False,
):
    if visitor_id is None:
        visitor_id = f"VIS_{uuid.uuid4().hex[:6]}"
    if timestamp is None:
        timestamp = datetime.now(timezone.utc).isoformat()
    return {
        "event_id": str(uuid.uuid4()),
        "store_id": store_id,
        "camera_id": "CAM_1",
        "visitor_id": visitor_id,
        "event_type": event_type,
        "timestamp": timestamp,
        "zone_id": zone_id,
        "dwell_ms": 0,
        "is_staff": is_staff,
        "confidence": 0.9,
        "metadata": {
            "queue_depth": queue_depth,
            "sku_zone": None,
            "session_seq": 1,
        },
    }


def _seed(events):
    resp = client.post("/events/ingest", json=events)
    assert resp.status_code == 200
    return resp.json()


# ──────────────────────────────────────────────────────────────────────
# 1. No anomalies for a healthy store
# ──────────────────────────────────────────────────────────────────────
def test_no_anomalies_healthy_store():
    """Seed recent normal events → anomalies list should be empty."""
    now = datetime.now(timezone.utc)
    events = []
    for i in range(5):
        vid = f"VIS_{i:06x}"
        events.append(_make_event(
            event_type="ENTRY", visitor_id=vid,
            timestamp=(now - timedelta(minutes=i)).isoformat(),
        ))
        events.append(_make_event(
            event_type="ZONE_ENTER", visitor_id=vid, zone_id="MAIN_FLOOR",
            timestamp=(now - timedelta(minutes=i, seconds=30)).isoformat(),
        ))
        events.append(_make_event(
            event_type="ZONE_ENTER", visitor_id=vid, zone_id="ENTRY_ZONE",
            timestamp=(now - timedelta(minutes=i, seconds=15)).isoformat(),
        ))
        events.append(_make_event(
            event_type="ZONE_ENTER", visitor_id=vid, zone_id="BILLING_AREA",
            timestamp=(now - timedelta(minutes=i, seconds=45)).isoformat(),
        ))
        events.append(_make_event(
            event_type="BILLING_QUEUE_JOIN", visitor_id=vid,
            zone_id="BILLING_AREA", queue_depth=2,
            timestamp=(now - timedelta(minutes=i, seconds=50)).isoformat(),
        ))
    _seed(events)

    resp = client.get("/stores/STORE_ANOM/anomalies")
    assert resp.status_code == 200
    data = resp.json()
    # Filter out DEAD_ZONE — those depend on 30-min window and zone coverage
    non_dead = [a for a in data["anomalies"] if a["type"] != "DEAD_ZONE"]
    assert len(non_dead) == 0


# ──────────────────────────────────────────────────────────────────────
# 2. Queue spike — WARN
# ──────────────────────────────────────────────────────────────────────
def test_queue_spike_warn():
    """Seed queue_depth=7 → BILLING_QUEUE_SPIKE with severity WARN."""
    event = _make_event(
        event_type="BILLING_QUEUE_JOIN",
        zone_id="BILLING_AREA",
        queue_depth=7,
    )
    _seed([event])

    resp = client.get("/stores/STORE_ANOM/anomalies")
    data = resp.json()
    spikes = [a for a in data["anomalies"] if a["type"] == "BILLING_QUEUE_SPIKE"]
    assert len(spikes) == 1
    assert spikes[0]["severity"] == "WARN"


# ──────────────────────────────────────────────────────────────────────
# 3. Queue spike — CRITICAL
# ──────────────────────────────────────────────────────────────────────
def test_queue_spike_critical():
    """Seed queue_depth=12 → BILLING_QUEUE_SPIKE with severity CRITICAL."""
    event = _make_event(
        event_type="BILLING_QUEUE_JOIN",
        zone_id="BILLING_AREA",
        queue_depth=12,
    )
    _seed([event])

    resp = client.get("/stores/STORE_ANOM/anomalies")
    data = resp.json()
    spikes = [a for a in data["anomalies"] if a["type"] == "BILLING_QUEUE_SPIKE"]
    assert len(spikes) == 1
    assert spikes[0]["severity"] == "CRITICAL"


# ──────────────────────────────────────────────────────────────────────
# 4. Dead zone detected
# ──────────────────────────────────────────────────────────────────────
def test_dead_zone_detected():
    """Seed zone events 35 minutes ago → DEAD_ZONE anomaly should appear."""
    old_ts = (datetime.now(timezone.utc) - timedelta(minutes=35)).isoformat()
    events = [
        _make_event(event_type="ENTRY", timestamp=old_ts),
        _make_event(event_type="ZONE_ENTER", zone_id="MAIN_FLOOR", timestamp=old_ts),
    ]
    _seed(events)

    resp = client.get("/stores/STORE_ANOM/anomalies")
    data = resp.json()
    dead_zones = [a for a in data["anomalies"] if a["type"] == "DEAD_ZONE"]
    assert len(dead_zones) > 0


# ──────────────────────────────────────────────────────────────────────
# 5. Anomaly has suggested_action
# ──────────────────────────────────────────────────────────────────────
def test_anomaly_has_suggested_action():
    """Any anomaly must have a non-empty suggested_action string."""
    event = _make_event(
        event_type="BILLING_QUEUE_JOIN",
        zone_id="BILLING_AREA",
        queue_depth=8,
    )
    _seed([event])

    resp = client.get("/stores/STORE_ANOM/anomalies")
    data = resp.json()
    for anomaly in data["anomalies"]:
        assert "suggested_action" in anomaly
        assert len(anomaly["suggested_action"]) > 0

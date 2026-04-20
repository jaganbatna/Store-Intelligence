"""
tests/test_metrics.py
FastAPI TestClient tests for the Store Intelligence API.

Uses in-memory SQLite for test isolation via reset_db() fixture.
"""

import json
import os
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

# Force in-memory DB for test isolation — must be set BEFORE importing app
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
    store_id="STORE_TEST_001",
    visitor_id=None,
    is_staff=False,
    confidence=0.9,
    zone_id=None,
    dwell_ms=0,
    queue_depth=None,
    timestamp=None,
):
    """Helper to build a valid event dict."""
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
        "dwell_ms": dwell_ms,
        "is_staff": is_staff,
        "confidence": confidence,
        "metadata": {
            "queue_depth": queue_depth,
            "sku_zone": None,
            "session_seq": 1,
        },
    }


# ──────────────────────────────────────────────────────────────────────
# 1. Metrics structure
# ──────────────────────────────────────────────────────────────────────
def test_metrics_structure():
    """POST some ENTRY events, GET /metrics, check all fields present."""
    events = [_make_event() for _ in range(3)]
    client.post("/events/ingest", json=events)

    resp = client.get(f"/stores/{events[0]['store_id']}/metrics")
    assert resp.status_code == 200
    data = resp.json()

    required_keys = {
        "store_id", "unique_visitors", "converted_visitors",
        "conversion_rate", "avg_dwell_by_zone", "queue_depth",
        "abandonment_rate", "generated_at",
    }
    assert required_keys.issubset(data.keys())


# ──────────────────────────────────────────────────────────────────────
# 2. Zero visitors → conversion_rate = 0.0
# ──────────────────────────────────────────────────────────────────────
def test_metrics_zero_visitors():
    """Fresh store_id with no events → conversion_rate = 0.0, not error."""
    resp = client.get("/stores/STORE_EMPTY_999/metrics")
    assert resp.status_code == 200
    data = resp.json()
    assert data["conversion_rate"] == 0.0
    assert data["unique_visitors"] == 0


# ──────────────────────────────────────────────────────────────────────
# 3. Idempotent ingest
# ──────────────────────────────────────────────────────────────────────
def test_ingest_idempotent():
    """Same event posted twice — second time accepted=0, duplicate=1."""
    event = _make_event()

    r1 = client.post("/events/ingest", json=[event])
    assert r1.status_code == 200
    assert r1.json()["accepted"] == 1

    r2 = client.post("/events/ingest", json=[event])
    assert r2.status_code == 200
    assert r2.json()["accepted"] == 0
    assert r2.json()["duplicate"] == 1


# ──────────────────────────────────────────────────────────────────────
# 4. Partial success
# ──────────────────────────────────────────────────────────────────────
def test_ingest_partial_success():
    """Batch with 1 valid + 1 invalid → accepted=1, rejected=1."""
    valid = _make_event()
    invalid = {"bad_key": "no_event_id"}  # missing required fields

    resp = client.post("/events/ingest", json=[valid, invalid])
    assert resp.status_code == 200
    data = resp.json()
    assert data["accepted"] == 1
    assert data["rejected"] == 1


# ──────────────────────────────────────────────────────────────────────
# 5. Funnel has 4 stages
# ──────────────────────────────────────────────────────────────────────
def test_funnel_has_four_stages():
    """GET /funnel returns list of exactly 4 stages."""
    store_id = "STORE_FUNNEL_TEST"
    events = [
        _make_event(event_type="ENTRY", store_id=store_id, visitor_id="VIS_f1"),
        _make_event(event_type="ZONE_ENTER", store_id=store_id, visitor_id="VIS_f1", zone_id="MAIN_FLOOR"),
        _make_event(event_type="BILLING_QUEUE_JOIN", store_id=store_id, visitor_id="VIS_f1", zone_id="BILLING_AREA"),
    ]
    client.post("/events/ingest", json=events)

    resp = client.get(f"/stores/{store_id}/funnel")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["funnel"]) == 4

    stage_names = [s["stage"] for s in data["funnel"]]
    assert stage_names == ["Entry", "Zone Visit", "Billing Queue", "Purchase"]


# ──────────────────────────────────────────────────────────────────────
# 6. Health returns store status
# ──────────────────────────────────────────────────────────────────────
def test_health_returns_store_status():
    """GET /health returns 'stores' dict with status info."""
    event = _make_event(store_id="STORE_HEALTH_01")
    client.post("/events/ingest", json=[event])

    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert "stores" in data
    assert data["service"] == "store-intelligence-api"
    assert data["status"] == "healthy"

"""
app/ingestion.py
POST /events/ingest — idempotent batch ingestion of detection events.
"""

import json
import sqlite3
from typing import List

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from app.db import get_db
from app.models import StoreEvent, IngestResponse

router = APIRouter(tags=["ingestion"])


@router.post("/events/ingest", response_model=IngestResponse)
def ingest_events(payload: List[dict]):
    """
    Accept up to 500 raw event dicts, validate, deduplicate, and insert.

    Fully idempotent — calling twice with the same payload returns the
    same logical result (second call shows duplicate counts).
    """
    if len(payload) > 500:
        raise HTTPException(
            status_code=400,
            detail="Batch size exceeds maximum of 500 events.",
        )

    accepted = 0
    rejected = 0
    duplicate = 0
    errors: List[str] = []

    try:
        conn = get_db()
    except Exception:
        raise HTTPException(
            status_code=503,
            detail={"error": "db_unavailable"},
        )

    try:
        for raw in payload:
            # --- Validate with Pydantic ---
            try:
                event = StoreEvent(**raw)
            except (ValidationError, Exception) as exc:
                rejected += 1
                errors.append(f"Validation error: {str(exc)[:200]}")
                continue

            # --- Idempotency check ---
            row = conn.execute(
                "SELECT 1 FROM events WHERE event_id = ?",
                (event.event_id,),
            ).fetchone()
            if row is not None:
                duplicate += 1
                continue

            # --- Insert ---
            meta_json = event.metadata.model_dump_json() if event.metadata else "{}"
            conn.execute(
                """
                INSERT INTO events
                    (event_id, store_id, camera_id, visitor_id, event_type,
                     timestamp, zone_id, dwell_ms, is_staff, confidence, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.store_id,
                    event.camera_id,
                    event.visitor_id,
                    event.event_type,
                    event.timestamp.isoformat(),
                    event.zone_id,
                    event.dwell_ms,
                    1 if event.is_staff else 0,
                    event.confidence,
                    meta_json,
                ),
            )
            accepted += 1

        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise HTTPException(
            status_code=503,
            detail={"error": "db_unavailable"},
        )
    finally:
        conn.close()

    return IngestResponse(
        accepted=accepted,
        rejected=rejected,
        duplicate=duplicate,
        errors=errors,
    )

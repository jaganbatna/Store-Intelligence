"""
app/metrics.py
GET /stores/{store_id}/metrics — live visitor, conversion, dwell, and queue metrics.
All metrics EXCLUDE is_staff=1 events.
"""

import json
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from app.db import get_db

router = APIRouter(tags=["metrics"])


@router.get("/stores/{store_id}/metrics")
def get_metrics(store_id: str):
    """
    Return live metrics for a store.  Always returns a valid response
    even when the store has zero events (never a 500 error).
    """
    try:
        conn = get_db()
    except Exception:
        raise HTTPException(status_code=503, detail={"error": "db_unavailable"})

    try:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        # --- Unique visitors (ENTRY events, non-staff, all-time) ---
        row = conn.execute(
            """
            SELECT COUNT(DISTINCT visitor_id) AS cnt
            FROM events
            WHERE store_id = ?
              AND event_type = 'ENTRY'
              AND is_staff = 0
            """,
            (store_id,),
        ).fetchone()
        unique_visitors = row["cnt"] if row else 0

        # --- Converted visitors (BILLING_QUEUE_JOIN, non-staff, all-time) ---
        row = conn.execute(
            """
            SELECT COUNT(DISTINCT visitor_id) AS cnt
            FROM events
            WHERE store_id = ?
              AND event_type = 'BILLING_QUEUE_JOIN'
              AND is_staff = 0
            """,
            (store_id,),
        ).fetchone()
        converted_visitors = row["cnt"] if row else 0

        conversion_rate = (
            round(converted_visitors / unique_visitors, 4)
            if unique_visitors > 0
            else 0.0
        )

        # --- Avg dwell by zone ---
        rows = conn.execute(
            """
            SELECT zone_id, AVG(dwell_ms) AS avg_dwell
            FROM events
            WHERE store_id = ?
              AND event_type = 'ZONE_DWELL'
              AND is_staff = 0
              AND zone_id IS NOT NULL
            GROUP BY zone_id
            """,
            (store_id,),
        ).fetchall()
        avg_dwell_by_zone = {r["zone_id"]: round(r["avg_dwell"], 1) for r in rows}

        # --- Latest queue_depth ---
        row = conn.execute(
            """
            SELECT metadata
            FROM events
            WHERE store_id = ?
              AND event_type IN ('BILLING_QUEUE_JOIN', 'BILLING_QUEUE_ABANDON')
              AND is_staff = 0
            ORDER BY timestamp DESC
            LIMIT 1
            """,
            (store_id,),
        ).fetchone()
        queue_depth = 0
        if row and row["metadata"]:
            try:
                meta = json.loads(row["metadata"])
                queue_depth = meta.get("queue_depth") or 0
            except (json.JSONDecodeError, TypeError):
                queue_depth = 0

        # --- Abandonment rate ---
        row_join = conn.execute(
            """
            SELECT COUNT(DISTINCT visitor_id) AS cnt
            FROM events
            WHERE store_id = ?
              AND event_type = 'BILLING_QUEUE_JOIN'
              AND is_staff = 0
            """,
            (store_id,),
        ).fetchone()
        join_count = row_join["cnt"] if row_join else 0

        row_abandon = conn.execute(
            """
            SELECT COUNT(DISTINCT visitor_id) AS cnt
            FROM events
            WHERE store_id = ?
              AND event_type = 'BILLING_QUEUE_ABANDON'
              AND is_staff = 0
            """,
            (store_id,),
        ).fetchone()
        abandon_count = row_abandon["cnt"] if row_abandon else 0

        abandonment_rate = (
            round(abandon_count / join_count, 4) if join_count > 0 else 0.0
        )

    finally:
        conn.close()

    return {
        "store_id": store_id,
        "unique_visitors": unique_visitors,
        "converted_visitors": converted_visitors,
        "conversion_rate": conversion_rate,
        "avg_dwell_by_zone": avg_dwell_by_zone,
        "queue_depth": queue_depth,
        "abandonment_rate": abandonment_rate,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }

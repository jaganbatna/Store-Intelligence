"""
app/anomalies.py
GET /stores/{store_id}/anomalies — real-time anomaly detection.
"""

import json
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, HTTPException

from app.db import get_db
from app.models import AnomalyItem

router = APIRouter(tags=["anomalies"])


@router.get("/stores/{store_id}/anomalies")
def get_anomalies(store_id: str):
    """
    Detect and return active anomalies for a store.

    Anomaly types:
      1. BILLING_QUEUE_SPIKE   (queue_depth > 5)
      2. CONVERSION_DROP       (today < 75 % of 7-day avg)
      3. DEAD_ZONE             (no ZONE_ENTER in 30 min)
    """
    try:
        conn = get_db()
    except Exception:
        raise HTTPException(status_code=503, detail={"error": "db_unavailable"})

    anomalies: list[dict] = []

    try:
        # ── 1. BILLING_QUEUE_SPIKE ────────────────────────────────────
        row = conn.execute(
            """
            SELECT metadata
            FROM events
            WHERE store_id = ?
              AND event_type IN ('BILLING_QUEUE_JOIN', 'BILLING_QUEUE_ABANDON')
            ORDER BY timestamp DESC
            LIMIT 1
            """,
            (store_id,),
        ).fetchone()

        if row and row["metadata"]:
            try:
                meta = json.loads(row["metadata"])
                qd = meta.get("queue_depth")
                if qd is not None and qd > 5:
                    severity = "CRITICAL" if qd > 10 else "WARN"
                    anomalies.append(
                        AnomalyItem(
                            type="BILLING_QUEUE_SPIKE",
                            severity=severity,
                            value=float(qd),
                            suggested_action="Open additional billing counter immediately.",
                        ).model_dump()
                    )
            except (json.JSONDecodeError, TypeError):
                pass

        # ── 2. CONVERSION_DROP ────────────────────────────────────────
        now = datetime.now(timezone.utc)
        today = now.strftime("%Y-%m-%d")
        seven_days_ago = (now - timedelta(days=7)).isoformat()

        # Today's conversion
        row_tv = conn.execute(
            """
            SELECT COUNT(DISTINCT visitor_id) AS cnt
            FROM events
            WHERE store_id = ? AND event_type = 'ENTRY'
              AND is_staff = 0 AND timestamp LIKE ?
            """,
            (store_id, f"{today}%"),
        ).fetchone()
        today_visitors = row_tv["cnt"] if row_tv else 0

        row_tc = conn.execute(
            """
            SELECT COUNT(DISTINCT visitor_id) AS cnt
            FROM events
            WHERE store_id = ? AND event_type = 'BILLING_QUEUE_JOIN'
              AND is_staff = 0 AND timestamp LIKE ?
            """,
            (store_id, f"{today}%"),
        ).fetchone()
        today_converted = row_tc["cnt"] if row_tc else 0

        today_rate = today_converted / today_visitors if today_visitors > 0 else 0.0

        # 7-day average conversion
        row_7v = conn.execute(
            """
            SELECT COUNT(DISTINCT visitor_id) AS cnt
            FROM events
            WHERE store_id = ? AND event_type = 'ENTRY'
              AND is_staff = 0 AND timestamp >= ?
            """,
            (store_id, seven_days_ago),
        ).fetchone()
        week_visitors = row_7v["cnt"] if row_7v else 0

        row_7c = conn.execute(
            """
            SELECT COUNT(DISTINCT visitor_id) AS cnt
            FROM events
            WHERE store_id = ? AND event_type = 'BILLING_QUEUE_JOIN'
              AND is_staff = 0 AND timestamp >= ?
            """,
            (store_id, seven_days_ago),
        ).fetchone()
        week_converted = row_7c["cnt"] if row_7c else 0

        week_rate = week_converted / week_visitors if week_visitors > 0 else 0.0

        if week_rate > 0 and today_rate < 0.75 * week_rate:
            anomalies.append(
                AnomalyItem(
                    type="CONVERSION_DROP",
                    severity="WARN",
                    value=round(today_rate, 4),
                    suggested_action="Check for stock issues or staff coverage gaps.",
                ).model_dump()
            )

        # ── 3. DEAD_ZONE ─────────────────────────────────────────────
        thirty_min_ago = (now - timedelta(minutes=30)).isoformat()
        two_hours_ago = (now - timedelta(hours=2)).isoformat()
        known_zones = ["ENTRY_ZONE", "MAIN_FLOOR", "BILLING_AREA"]
        
        note = None

        recent_event = conn.execute(
            "SELECT 1 FROM events WHERE store_id = ? AND timestamp >= ? LIMIT 1",
            (store_id, two_hours_ago),
        ).fetchone()

        if not recent_event:
            note = "Skipped DEAD_ZONE detection: no events in the last 2 hours."
        else:
            for zone_id in known_zones:
                row = conn.execute(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM events
                    WHERE store_id = ?
                      AND event_type = 'ZONE_ENTER'
                      AND zone_id = ?
                      AND timestamp >= ?
                    """,
                    (store_id, zone_id, thirty_min_ago),
                ).fetchone()
    
                if row and row["cnt"] == 0:
                    anomalies.append(
                        AnomalyItem(
                            type="DEAD_ZONE",
                            severity="INFO",
                            zone_id=zone_id,
                            suggested_action=f"Zone {zone_id} has had no visitors in 30 min.",
                        ).model_dump()
                    )

    finally:
        conn.close()

    response = {
        "store_id": store_id,
        "anomalies": anomalies,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
    if note:
        response["note"] = note
        
    return response

"""
app/health.py
GET /health — service health check with per-store feed-lag monitoring.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from app.db import get_db

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check():
    """
    Return service health and per-store feed status.
    A store with > 10 minutes lag is flagged as STALE_FEED.
    """
    try:
        conn = get_db()
    except Exception:
        raise HTTPException(status_code=503, detail={"error": "db_unavailable"})

    stores_status = {}
    now = datetime.now(timezone.utc)

    try:
        rows = conn.execute(
            """
            SELECT store_id, MAX(timestamp) AS last_ts
            FROM events
            GROUP BY store_id
            """
        ).fetchall()

        for row in rows:
            store_id = row["store_id"]
            last_ts_str = row["last_ts"]

            try:
                last_ts = datetime.fromisoformat(last_ts_str)
                # Ensure timezone-aware
                if last_ts.tzinfo is None:
                    last_ts = last_ts.replace(tzinfo=timezone.utc)
                lag_minutes = round((now - last_ts).total_seconds() / 60, 1)
            except (ValueError, TypeError):
                lag_minutes = 999.0
                last_ts_str = "unknown"

            status = "STALE_FEED" if lag_minutes > 10 else "OK"
            stores_status[store_id] = {
                "last_event_at": last_ts_str,
                "lag_minutes": lag_minutes,
                "status": status,
            }
    finally:
        conn.close()

    return {
        "service": "store-intelligence-api",
        "status": "healthy",
        "stores": stores_status,
        "checked_at": now.isoformat(),
    }

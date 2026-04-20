"""
app/funnel.py
GET /stores/{store_id}/funnel — session-level conversion funnel.
De-duplicated by DISTINCT visitor_id at every stage.
"""

from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, HTTPException

from app.db import get_db

router = APIRouter(tags=["funnel"])


@router.get("/stores/{store_id}/funnel")
def get_funnel(store_id: str):
    """
    Return the four-stage conversion funnel:
      Entry → Zone Visit → Billing Queue → Purchase

    Purchase = visitors who were in BILLING_AREA within 5 min before
    any POS transaction timestamp for the same store.
    """
    try:
        conn = get_db()
    except Exception:
        raise HTTPException(status_code=503, detail={"error": "db_unavailable"})

    try:
        # Stage 1 — Entry (distinct non-staff visitors with ENTRY event)
        row = conn.execute(
            """
            SELECT COUNT(DISTINCT visitor_id) AS cnt
            FROM events
            WHERE store_id = ? AND event_type = 'ENTRY' AND is_staff = 0
            """,
            (store_id,),
        ).fetchone()
        entry_count = row["cnt"] if row else 0

        # Stage 2 — Zone Visit (visitors who triggered at least one ZONE_ENTER)
        row = conn.execute(
            """
            SELECT COUNT(DISTINCT visitor_id) AS cnt
            FROM events
            WHERE store_id = ? AND event_type = 'ZONE_ENTER' AND is_staff = 0
            """,
            (store_id,),
        ).fetchone()
        zone_visit_count = row["cnt"] if row else 0

        # Stage 3 — Billing Queue
        row = conn.execute(
            """
            SELECT COUNT(DISTINCT visitor_id) AS cnt
            FROM events
            WHERE store_id = ? AND event_type = 'BILLING_QUEUE_JOIN' AND is_staff = 0
            """,
            (store_id,),
        ).fetchone()
        billing_count = row["cnt"] if row else 0

        # Stage 4 — Purchase (visitors in BILLING_AREA within 5 min before a POS txn)
        purchase_count = 0
        txn_rows = conn.execute(
            "SELECT timestamp FROM pos_transactions WHERE store_id = ?",
            (store_id,),
        ).fetchall()

        if txn_rows:
            for txn in txn_rows:
                try:
                    txn_ts = datetime.fromisoformat(txn["timestamp"])
                except (ValueError, TypeError):
                    continue
                window_start = (txn_ts - timedelta(minutes=5)).isoformat()
                txn_ts_str = txn_ts.isoformat()

                row = conn.execute(
                    """
                    SELECT COUNT(DISTINCT visitor_id) AS cnt
                    FROM events
                    WHERE store_id = ?
                      AND zone_id = 'BILLING_AREA'
                      AND is_staff = 0
                      AND timestamp BETWEEN ? AND ?
                    """,
                    (store_id, window_start, txn_ts_str),
                ).fetchone()
                purchase_count += row["cnt"] if row else 0

        # Ensure monotonic decrease — purchase can't exceed billing
        purchase_count = min(purchase_count, billing_count)

    finally:
        conn.close()

    # Build funnel with drop percentages
    stages = [
        ("Entry", entry_count),
        ("Zone Visit", zone_visit_count),
        ("Billing Queue", billing_count),
        ("Purchase", purchase_count),
    ]

    funnel = []
    for i, (stage_name, count) in enumerate(stages):
        if i == 0:
            drop_pct = 0.0
        else:
            prev_count = stages[i - 1][1]
            if prev_count > 0:
                drop_pct = max(0.0, round((1 - count / prev_count) * 100, 1))
            else:
                drop_pct = 0.0
        funnel.append({"stage": stage_name, "count": count, "drop_pct": drop_pct})

    return {
        "store_id": store_id,
        "funnel": funnel,
    }

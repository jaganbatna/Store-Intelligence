"""
app/main.py
FastAPI application — includes all routers, structured request logging,
global exception handling, and the /heatmap endpoint.
"""

import json
import time
import uuid
import logging
from datetime import datetime, timezone

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from app.db import get_db
from app.ingestion import router as ingestion_router
from app.metrics import router as metrics_router
from app.funnel import router as funnel_router
from app.anomalies import router as anomalies_router
from app.health import router as health_router

# ---------------------------------------------------------------------------
# App — MUST be created BEFORE add_middleware
# ---------------------------------------------------------------------------
app = FastAPI(
    title="Store Intelligence API",
    description="End-to-end CCTV analytics pipeline for retail stores.",
    version="1.0.0",
)

# CORS — add AFTER app is created
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(ingestion_router)
app.include_router(metrics_router)
app.include_router(funnel_router)
app.include_router(anomalies_router)
app.include_router(health_router)

logger = logging.getLogger("store_intelligence")
logging.basicConfig(level=logging.INFO)


# ---------------------------------------------------------------------------
# Request-logging middleware
# ---------------------------------------------------------------------------
@app.middleware("http")
async def log_requests(request: Request, call_next):
    trace_id = str(uuid.uuid4())
    start = time.perf_counter()
    response = await call_next(request)
    latency_ms = round((time.perf_counter() - start) * 1000, 2)
    log_line = json.dumps({
        "trace_id": trace_id,
        "endpoint": str(request.url.path),
        "latency_ms": latency_ms,
        "status_code": response.status_code,
    })
    logger.info(log_line)
    response.headers["X-Trace-Id"] = trace_id
    return response


# ---------------------------------------------------------------------------
# Global exception handler
# ---------------------------------------------------------------------------
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    if isinstance(exc, HTTPException):
        raise exc
    logger.exception("Unhandled exception on %s", request.url.path)
    return JSONResponse(
        status_code=500,
        content={"error": "internal_error", "detail": str(exc)},
    )


# ---------------------------------------------------------------------------
# GET /stores/{store_id}/heatmap
# ---------------------------------------------------------------------------
@app.get("/stores/{store_id}/heatmap", tags=["heatmap"])
def get_heatmap(store_id: str):
    try:
        conn = get_db()
    except Exception:
        raise HTTPException(status_code=503, detail={"error": "db_unavailable"})

    try:
        rows = conn.execute(
            """
            SELECT zone_id,
                   COUNT(*) AS visit_count,
                   AVG(dwell_ms) AS avg_dwell_ms
            FROM events
            WHERE store_id = ?
              AND event_type = 'ZONE_ENTER'
              AND is_staff = 0
              AND zone_id IS NOT NULL
            GROUP BY zone_id
            """,
            (store_id,),
        ).fetchall()

        zones = []
        max_visits = max((r["visit_count"] for r in rows), default=1)
        for r in rows:
            score = round(r["visit_count"] / max_visits * 100) if max_visits > 0 else 0
            zones.append({
                "zone_id": r["zone_id"],
                "visit_count": r["visit_count"],
                "avg_dwell_ms": round(r["avg_dwell_ms"], 1) if r["avg_dwell_ms"] else 0,
                "normalized_score": score,
            })

        session_row = conn.execute(
            """
            SELECT COUNT(DISTINCT visitor_id) AS cnt
            FROM events
            WHERE store_id = ? AND event_type = 'ENTRY' AND is_staff = 0
            """,
            (store_id,),
        ).fetchone()
        session_count = session_row["cnt"] if session_row else 0
        data_confidence = "HIGH" if session_count >= 20 else "LOW"

    finally:
        conn.close()

    return {
        "store_id": store_id,
        "zones": zones,
        "data_confidence": data_confidence,
    }
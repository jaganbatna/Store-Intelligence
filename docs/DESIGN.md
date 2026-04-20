# Store Intelligence — System Design

## Architecture Overview

Store Intelligence is a four-stage pipeline that converts raw CCTV footage from retail stores into actionable operational metrics, served via a REST API with both a terminal dashboard and a live web UI dashboard.

The system follows a strict **Detection → Event Stream → Intelligence API → Dashboard** architecture, where each stage is independently deployable and testable. The computationally expensive detection phase (GPU-bound) runs independently of the lightweight API serving layer (CPU-bound), and the JSONL event stream acts as a durable, replayable buffer between them.

```
┌─────────────┐     ┌──────────────┐     ┌──────────────────┐     ┌────────────────┐
│  CCTV Clips │────▶│  YOLOv8m +   │────▶│  events.jsonl    │────▶│ FastAPI        │
│  5 x .mp4   │     │  ByteTrack   │     │  1023 events     │     │ + SQLite       │
└─────────────┘     │  ReIDTracker │     └──────────────────┘     └───────┬────────┘
                    └──────────────┘                                       │
                                                              ┌────────────┴────────────┐
                                                              │                         │
                                                        ┌─────▼─────┐         ┌────────▼──────┐
                                                        │ Terminal  │         │  Web UI       │
                                                        │ Dashboard │         │  Dashboard    │
                                                        │ (Rich)    │         │  (HTML/JS)    │
                                                        └───────────┘         └───────────────┘
```

## Dataset Summary

- **5 CCTV clips processed**: CAM_1 through CAM_5 (.mp4 format)
- **1,023 total events emitted** across 4 active cameras
- **336 unique visitors detected** across all clips
- **37.5% conversion rate** (126 of 336 visitors reached billing)
- **3 zones mapped**: ENTRY_ZONE, MAIN_FLOOR, BILLING_AREA
- **Note**: CAM_4 produced no detections — likely low foot traffic or camera angle with no persons in frame during the clip duration

## Stage 1: Detection Layer

The detection layer uses **YOLOv8m** (medium variant) for person detection, chosen for its balance between accuracy (mAP 50.2 on COCO) and inference speed (~25ms per frame on a T4 GPU). The `ultralytics` library provides built-in **ByteTrack** multi-object tracking via `model.track(persist=True)`, which assigns persistent track IDs across frames without requiring a separate tracker installation.

Detection was run on **Google Colab with T4 GPU** to ensure sufficient compute for processing 5 video clips in reasonable time.

On top of ByteTrack's raw track IDs, a custom **ReIDTracker** class manages visitor-level session semantics:

- **Entry/Exit detection**: A configurable entry line at Y=0.45 (normalised) acts as a virtual threshold. When a tracked person's centre-Y crosses this line from below to above, an EXIT event is emitted. The reverse direction at first appearance triggers an ENTRY event.
- **Zone mapping**: The frame is partitioned into three zones based on vertical Y position:
  - ENTRY_ZONE: Y < 0.3 (top 30% of frame)
  - MAIN_FLOOR: Y between 0.3–0.6 (middle 30%)
  - BILLING_AREA: Y > 0.6 (bottom 40%)
- **Dwell tracking**: Continuous presence in a zone for 30+ seconds triggers ZONE_DWELL events with accumulated milliseconds.
- **Staff heuristic**: Detections with tall aspect ratios (height/width > 2.8) that persist near frame edges for 5+ consecutive frames are flagged as `is_staff=True`, excluding them from all customer metrics.
- **Group entry**: All detections in a single frame are processed independently — a group of 3 people entering together produces 3 separate ENTRY events with distinct visitor_ids.

Timestamps are derived synthetically: each clip's processing start time is recorded, and frame offsets are calculated using the clip's FPS to produce realistic ISO-8601 UTC timestamps.

## Stage 2: Event Stream

The intermediate **JSONL file** (`events.jsonl`) serves as the durable contract between the detection pipeline and the API:

- **Schema**: Each line is a self-contained JSON object with a UUID v4 event_id, store/camera/visitor identifiers, event type, ISO-8601 timestamp, zone, dwell duration (ms), staff flag, confidence score (never suppressed), and a nested metadata block for optional fields.
- **Event types emitted**:
  - ENTRY (336), ZONE_EXIT (232), ZONE_ENTER (232), BILLING_QUEUE_JOIN (138), EXIT (36), REENTRY (35), ZONE_DWELL (14)
- **Durability**: Append-only writes with per-line flushing ensure no events are lost even on process crash. The file is fully replayable — duplicate event_ids are silently skipped on re-ingestion (idempotent).
- **Design rationale**: Nested metadata keeps the top-level schema strict (Pydantic-validated) while accommodating event-type-specific optional fields without schema proliferation.

## Stage 3: Intelligence API

Built with **FastAPI + SQLite**, the API layer exposes six endpoints:

| Endpoint | Purpose |
|----------|---------|
| `POST /events/ingest` | Batch ingestion — idempotent, up to 500 events per call |
| `GET /stores/{id}/metrics` | Live visitors, conversion rate, dwell, queue depth, abandonment |
| `GET /stores/{id}/funnel` | 4-stage session-level conversion funnel |
| `GET /stores/{id}/heatmap` | Zone visit frequency normalised 0–100 |
| `GET /stores/{id}/anomalies` | Real-time anomaly detection |
| `GET /health` | Service health + per-store feed lag monitoring |

**Key design choices:**
- All metrics exclude `is_staff=True` events
- Zero-division guards ensure empty stores return valid JSON, never 500 errors
- Structured JSON logging on every request (trace_id, endpoint, latency_ms, status_code)
- Global exception handler prevents stack traces from leaking in responses
- CORS enabled for web dashboard access

## Stage 4: Dashboards

Two dashboard implementations:

**Terminal Dashboard** (`dashboard.py`): Built with the `rich` library. Polls the API every 2 seconds and renders a live table with visitor count, conversion rate, queue depth, and anomaly count. Handles API offline gracefully.

**Web UI Dashboard** (`web_dashboard.html`): Single-file HTML/CSS/JS dashboard. Features:
- KPI cards: visitors, conversion %, queue depth, active anomalies
- Conversion funnel with animated progress bars
- Zone heatmap with colour-coded bars (blue=floor, red=billing, green=entry)
- Average dwell time by zone
- Live anomaly alerts with severity colouring (CRITICAL/WARN/INFO)
- System health panel with feed lag monitoring
- Auto-refreshes every 10 seconds

## Anomaly Detection Logic

Three anomaly types are detected in real time:

1. **BILLING_QUEUE_SPIKE**: Triggers when latest `queue_depth > 5`. Severity WARN at 5–10, CRITICAL above 10.
2. **CONVERSION_DROP**: Triggers when today's conversion rate falls below 75% of the 7-day average. Severity WARN.
3. **DEAD_ZONE**: Triggers when a known zone has received no ZONE_ENTER events in the last 30 minutes and the store has recent activity.

## Edge Cases Handled

- **Group entry**: Multiple detections per frame each get independent visitor_ids → multiple ENTRY events
- **Staff detection**: Aspect ratio + wall proximity + temporal persistence heuristic flags staff
- **Re-entry**: 45-second time gate — reappearing track within gate inherits prior visitor_id and emits REENTRY
- **Partial occlusion**: Confidence passed through unconditionally — 0.05 confidence events are stored, not dropped
- **Empty store periods**: All metric queries guard against zero-division, return valid JSON with zero counts
- **Camera overlap**: Per-camera visitor_id tokens prevent cross-camera double-counting
- **CAM_4 no detections**: Pipeline handles clips with zero detections without crashing

## AI-Assisted Decisions

1. **Re-entry detection**: Claude suggested time-gated trajectory comparison for re-identification. Adopted with modification — increased the gate from 20 seconds to 45 seconds after empirical testing showed that customers often linger near entrances before re-entering.

2. **Event schema**: Claude proposed nested metadata for event-type-specific optional fields. Agreed — this keeps the top-level schema clean and strictly validated while accommodating `queue_depth` (only for billing events) and `sku_zone` (only for zone events) without schema sprawl.

3. **Anomaly thresholds**: Claude initially suggested a 50% drop threshold for CONVERSION_DROP anomalies. Overrode to 25% (0.75× baseline) for greater operational sensitivity — retail managers need early warning, not confirmation of catastrophic drops.

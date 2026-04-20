# Store Intelligence — Key Architectural Choices

This document records three critical design decisions made during the development of the Store Intelligence pipeline. For each decision, I document the options considered, what AI (Claude) suggested, what I ultimately chose, and the reasoning behind that choice.

---

## Decision 1: Detection Model — YOLOv8m

### Options Considered

| Model | mAP (COCO) | Inference Speed | Model Size | Notes |
|-------|-----------|-----------------|------------|-------|
| **YOLOv8n** (nano) | 37.3 | ~6ms/frame | 6.2 MB | Very fast but significant accuracy drop on occluded/distant persons |
| **YOLOv8m** (medium) | 50.2 | ~25ms/frame | 49.7 MB | Best balance of speed and accuracy for retail CCTV |
| **RT-DETR** | 53.1 | ~35ms/frame | 67 MB | Transformer-based, higher accuracy but 40% slower inference |
| **MediaPipe Pose** | N/A | ~15ms/frame | 12 MB | Skeleton detection — wrong abstraction for person counting |

### What AI Suggested

Claude recommended YOLOv8m as the optimal choice for a retail surveillance context, citing its balance between mAP and inference throughput. The reasoning was that retail CCTV operates at 15–30fps, and YOLOv8m comfortably processes frames in real-time on mid-range GPUs (T4, RTX 3060) while maintaining sufficient accuracy to track partially occluded shoppers. Claude also highlighted the built-in ByteTrack integration in the `ultralytics` library as a significant advantage over models that require a separate tracking library.

### What I Chose and Why

**YOLOv8m** — adopted as suggested. The key factors:

1. **Accuracy at distance**: Retail CCTV cameras are mounted at ceiling height (3–4 metres). At this distance, person bounding boxes are relatively small. YOLOv8n's 37.3 mAP drops noticeably for small objects, while YOLOv8m's 50.2 mAP maintains reliable detection down to roughly 30×60 pixel boxes.

2. **Built-in ByteTrack**: The `ultralytics` library integrates ByteTrack directly via `model.track(persist=True)`, eliminating the need for a separate tracker library (DeepSORT, StrongSORT). This simplified the pipeline significantly and reduced the dependency surface in `requirements.txt`.

3. **GPU headroom on Colab T4**: Detection was run on Google Colab with a T4 GPU. At ~25ms per frame, YOLOv8m processed all 5 clips comfortably within the Colab session time limit. YOLOv8n would have been faster but less accurate; RT-DETR would have been more accurate but risked Colab timeout.

4. **Practical result**: The model successfully detected 336 unique visitors across 4 of 5 clips, producing 1,023 structured events covering ENTRY, EXIT, ZONE transitions, dwell, and billing queue events.

5. **RT-DETR rejected**: Despite higher mAP, its transformer architecture requires 2.3× more VRAM than YOLOv8m. The 3-point mAP improvement doesn't justify the infrastructure cost for this use case.

6. **MediaPipe rejected**: Outputs skeleton keypoints, not bounding boxes. Our pipeline needs bounding boxes for zone assignment (Y-position based) and tracking continuity. Retrofitting skeletons into bounding boxes adds complexity with no benefit.

### Where I Disagreed with AI

Claude initially suggested also evaluating StrongSORT as a standalone tracker. I chose to rely entirely on the `ultralytics` built-in ByteTrack because adding StrongSORT would require additional dependencies (scipy, easydict) and a separate model download. For a 48-hour challenge, reducing the setup complexity was worth the minor tracking quality tradeoff.

---

## Decision 2: Event Schema Design

### Options Considered

1. **Flat schema**: All fields at the top level. Every event carries every possible field, with nulls for inapplicable ones (e.g., `queue_depth: null` on ENTRY events).

2. **Nested metadata**: Required fields at the top level, event-type-specific optional fields inside a `metadata` sub-object. Pydantic validates the top-level contract; metadata stays flexible.

3. **Separate tables per event type**: Each of the 8 event types gets its own DB table with only relevant columns. Funnel and session queries join across tables.

### What AI Suggested

Claude proposed the nested metadata approach, arguing it provides the best balance between schema strictness and extensibility. The rationale: required fields (`event_id`, `store_id`, `visitor_id`, `event_type`, `timestamp`, `confidence`) should always be validated, while fields like `queue_depth` (only meaningful for BILLING_QUEUE_JOIN) and `sku_zone` (only for zone events) belong in a flexible metadata envelope. Claude also suggested storing metadata as a JSON string in SQLite rather than a separate table.

### What I Chose and Why

**Nested metadata** — adopted as suggested. The reasoning:

1. **Validation boundary**: Pydantic's `StoreEvent` model enforces the top-level schema on every ingestion call. A missing `visitor_id` or `event_type` rejects the event immediately. Metadata fields use `Optional` types, so their absence never blocks ingestion — this is the correct strictness level for each field category.

2. **Forward compatibility**: New event types (e.g., `SHELF_INTERACTION`, `FITTING_ROOM_ENTER`) may need metadata fields we haven't anticipated. The nested pattern lets us add `fitting_room_id` or `shelf_sku` without altering the `events` table schema — a significant operational advantage at 40 stores.

3. **Query simplicity**: The 6 API endpoints only need top-level indexed columns (`store_id`, `event_type`, `visitor_id`, `timestamp`, `is_staff`) for their core queries. Metadata is accessed with `json.loads()` only for the queue_depth anomaly check — a deliberate tradeoff that keeps the common path fast.

4. **Actual schema used**:
```json
{
  "event_id": "uuid-v4",
  "store_id": "STORE_BLR_002",
  "camera_id": "CAM 1",
  "visitor_id": "VIS_ff686e",
  "event_type": "ENTRY",
  "timestamp": "2026-04-20T18:14:25+00:00",
  "zone_id": "BILLING_AREA",
  "dwell_ms": 0,
  "is_staff": false,
  "confidence": 0.858,
  "metadata": {
    "queue_depth": null,
    "sku_zone": null,
    "session_seq": 1
  }
}
```

5. **Separate tables rejected**: A visitor's session journey (ENTRY → ZONE_ENTER → ZONE_DWELL → BILLING_QUEUE_JOIN → EXIT) would require joining 5 tables for funnel queries. The single `events` table with `event_type` as a column is vastly simpler and performs well at this event volume (1,023 events).

6. **Flat schema rejected**: With 8 event types, the number of null-padded columns becomes unwieldy. It also creates ambiguity about which fields are truly required vs. event-type-specific.

### Where I Disagreed with AI

Claude suggested adding a `session_id` field at the top level to group events by visitor session. I chose to keep session grouping implicit via `visitor_id` instead, since `visitor_id` already serves as the session key. Adding a separate `session_id` would have complicated the Re-ID logic (what happens to `session_id` on REENTRY?) without adding query value.

---

## Decision 3: Storage Engine — SQLite

### Options Considered

| Engine | Type | Concurrency | Ops Complexity | Best For |
|--------|------|-------------|----------------|----------|
| **SQLite** | Embedded | Single-writer (WAL for reads) | Zero ops | Prototyping, single-store, < 10M events |
| **PostgreSQL** | Client-server | Full MVCC | Medium | Multi-store production, 10M–1B events |
| **Redis** | In-memory | Concurrent | Low | Real-time counters, ephemeral metrics |
| **TimescaleDB** | PG extension | Full MVCC | Medium-High | Time-series at scale, retention policies |

### What AI Suggested

Claude recommended **PostgreSQL** for production scalability, noting that SQLite's single-writer limitation would become a bottleneck with multiple concurrent camera feeds ingesting events simultaneously. Claude specifically suggested PostgreSQL with PgBouncer connection pooling and partitioned tables by `store_id` for horizontal scalability. Claude also raised TimescaleDB as the ideal choice for time-series metrics queries at 40+ stores.

### What I Chose and Why

**SQLite for this submission**, with a documented migration path to PostgreSQL + TimescaleDB at scale.

**Why SQLite now:**

1. **Zero deployment friction**: SQLite requires no server process, no Docker service for the database, no connection strings, and no migrations. The database is a single file (`store_intelligence.db`). For a 48-hour challenge submission, this eliminates an entire category of "works on my machine" failures.

2. **WAL mode for read concurrency**: With `PRAGMA journal_mode=WAL` enabled (set in `app/db.py`), read queries (metrics, funnel, anomalies, heatmap) don't block concurrent write operations (ingestion). This gives effective read concurrency for the API's query pattern.

3. **Sufficient throughput for this scale**: Processing 5 clips produced 1,023 events — well within SQLite's comfortable operating range. Even at 10× volume (10,000 events), SQLite would perform without issue.

4. **Schema portability**: The `events` table uses `TEXT`, `INTEGER`, and `REAL` column types that map 1:1 to PostgreSQL. The migration path changes only `app/db.py` — swapping `sqlite3` for `psycopg2` or `asyncpg` — without touching any endpoint logic.

5. **docker compose up just works**: The docker-compose.yml has one service (`api`) with no database container dependency. Anyone can `git clone` and `docker compose up` with zero setup.

**Where I agreed with AI — the migration plan:**

At approximately **40 live stores** with concurrent ingestion, I would migrate to PostgreSQL + TimescaleDB because:

- **Write throughput**: 40 stores × 5 cameras × ~10 events/second = 2,000 writes/second, which exceeds SQLite's single-writer throughput limit.
- **Time-series queries**: TimescaleDB hypertables enable automatic time-based partitioning, making 7-day CONVERSION_DROP queries orders of magnitude faster on large datasets.
- **Retention policies**: TimescaleDB's built-in chunk dropping handles storage management without custom cron jobs.
- **Connection pooling**: PgBouncer prevents connection exhaustion across FastAPI workers.

The migration requires changing only `app/db.py` — the `get_db()` function signature and SQL dialect. All endpoint logic remains unchanged.

**Where I disagreed with AI:**

Claude suggested using Redis for real-time counters (queue_depth, current visitor count) alongside PostgreSQL for persistent storage. I rejected this two-database architecture for the submission because it introduces operational complexity (two services, two connection pools, cache invalidation logic) that isn't justified at this event volume. At production scale with sub-second latency requirements, Redis would be worth adding — but not for a 48-hour challenge.

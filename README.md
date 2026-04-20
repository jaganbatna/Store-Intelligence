# Store Intelligence API

## What This Is

End-to-end CCTV analytics pipeline for retail stores. Converts raw video footage into live store metrics via a REST API.

The system runs YOLOv8m person detection + ByteTrack multi-object tracking on CCTV clips, emits structured events (entry, exit, zone transitions, dwell, billing queue), stores them in SQLite, and exposes real-time metrics, conversion funnels, heatmaps, and anomaly detection through a FastAPI service.

## Setup in 5 Commands

```bash
git clone <repo> && cd store-intelligence
pip install -r requirements.txt
bash pipeline/run.sh
docker compose up --build
python dashboard.py
```

## How to Run Detection Against Clips

1. Place your `.mp4` / `.avi` / `.mov` clips in the `./clips/` folder
2. Run: `bash pipeline/run.sh`
3. Events are written to `./events.jsonl`
4. The script automatically feeds events into the API

### Manual Pipeline Run

```bash
python pipeline/detect.py \
  --clips ./clips \
  --store_id STORE_BLR_002 \
  --output ./events.jsonl
```

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/events/ingest` | POST | Ingest detection events (batches up to 500) |
| `/stores/{id}/metrics` | GET | Live visitor + conversion metrics |
| `/stores/{id}/funnel` | GET | Conversion funnel by stage |
| `/stores/{id}/heatmap` | GET | Zone visit heatmap with normalised scores |
| `/stores/{id}/anomalies` | GET | Active operational anomalies |
| `/health` | GET | Service health + feed status |

### Example Responses

**Metrics** (`GET /stores/STORE_BLR_002/metrics`):
```json
{
  "store_id": "STORE_BLR_002",
  "unique_visitors": 47,
  "converted_visitors": 12,
  "conversion_rate": 0.2553,
  "avg_dwell_by_zone": {"MAIN_FLOOR": 45200.5, "BILLING_AREA": 18300.0},
  "queue_depth": 3,
  "abandonment_rate": 0.08,
  "generated_at": "2026-04-19T16:00:00+00:00"
}
```

**Anomalies** (`GET /stores/STORE_BLR_002/anomalies`):
```json
{
  "store_id": "STORE_BLR_002",
  "anomalies": [
    {
      "type": "BILLING_QUEUE_SPIKE",
      "severity": "WARN",
      "value": 7.0,
      "suggested_action": "Open additional billing counter immediately."
    }
  ],
  "checked_at": "2026-04-19T16:00:00+00:00"
}
```

## Running Tests

```bash
pytest tests/ --cov=app --cov-report=term-missing
```

## Live Dashboard

```bash
python dashboard.py
```

The dashboard polls the API every 2 seconds and displays a live terminal table with visitor count, conversion rate, queue depth, and active anomalies.

**API URL**: http://localhost:8080  
**Interactive Docs**: http://localhost:8080/docs

## Docker

```bash
docker compose up --build
```

The API starts on port 8080 with automatic health checks.

## Architecture

See [docs/DESIGN.md](docs/DESIGN.md) for the full system design document.  
See [docs/CHOICES.md](docs/CHOICES.md) for key architectural decisions and trade-offs.

## Project Structure

```text
store-intelligence/
├── pipeline/
│   ├── detect.py          # YOLOv8m detection + tracking
│   ├── tracker.py         # ReIDTracker session management
│   ├── emit.py            # JSONL event emitter
│   └── run.sh             # One-command pipeline runner
├── app/
│   ├── __init__.py
│   ├── main.py            # FastAPI app + middleware + heatmap
│   ├── models.py          # Pydantic schemas
│   ├── db.py              # SQLite setup + auto-migration
│   ├── ingestion.py       # POST /events/ingest
│   ├── metrics.py         # GET /stores/{id}/metrics
│   ├── funnel.py          # GET /stores/{id}/funnel
│   ├── anomalies.py       # GET /stores/{id}/anomalies
│   └── health.py          # GET /health
├── tests/
│   ├── test_pipeline.py   # Event emitter tests
│   ├── test_metrics.py    # API endpoint tests
│   └── test_anomalies.py  # Anomaly detection tests
├── docs/
│   ├── DESIGN.md          # System design document
│   └── CHOICES.md         # Architectural decisions
├── web_dashboard.html     # HTML-based frontend dashboard
├── dashboard.py           # Rich terminal dashboard
├── docker-compose.yml     # Docker deployment
├── Dockerfile
├── requirements.txt
├── conftest.py            # Pytest configuration
├── events.jsonl           # Generated event stream
├── store_intelligence.db  # SQLite database
└── README.md
```

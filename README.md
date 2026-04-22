# Store Intelligence API

![Store Intelligence](https://img.shields.io/badge/Status-Active-success) ![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue) ![FastAPI](https://img.shields.io/badge/FastAPI-0.103%2B-00a393) ![YOLOv8](https://img.shields.io/badge/YOLO-v8m-yellow)

## What This Is

End-to-end CCTV analytics pipeline for retail stores. It converts raw video footage into actionable, live store metrics via a REST API.

The system runs **YOLOv8m person detection** + **ByteTrack multi-object tracking** on CCTV clips. It emits structured lifecycle events (entry, exit, zone transitions, dwell times, and billing queue actions), stores them in a highly optimized SQLite database, and exposes real-time metrics, conversion funnels, heatmaps, and anomaly detection through a **FastAPI service**.

---

## 🚀 Quick Setup

### 1. Install Dependencies
Clone the repository, create a virtual environment, and install requirements:
```bash
git clone <repo> && cd store-intelligence
python -m venv venv

# On Windows:
venv\Scripts\activate
# On Linux/macOS:
source venv/bin/activate

pip install -r requirements.txt
```

### 2. Start the API Server
Start the backend FastAPI server so it can receive events:
```bash
uvicorn app.main:app --reload
```
*(The API will be available at http://localhost:8000)*

### 3. Run Detection & Ingest Data (New Terminal Window)
While the server is running, open a new terminal, activate the environment, and run the pipeline:
```bash
# Process video clips and generate events:
python pipeline/detect.py --clips ./clips --store_id STORE_BLR_002 --output ./events.jsonl

# Ingest the generated events into your running API:
python pipeline/ingest.py
```

### 4. Open the Live Dashboard
To view live metrics and anomalies in your terminal:
```bash
python dashboard.py
```
*(The dashboard polls the API every 2 seconds and displays a live terminal table)*

---

## 🐋 Running via Docker (Alternative)

If you prefer to run the application completely containerized:

```bash
docker compose up --build
```
> **Note:** The Docker configuration exposes the API on port `8080`. Interactive API Docs will be available at http://localhost:8080/docs.

---

## 📡 API Endpoints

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

---

## 🧪 Testing

To run the automated test suite with coverage reporting:
```bash
pytest tests/ --cov=app --cov-report=term-missing
```

---

## 🏗️ Architecture & Design

* **System Design**: See [docs/DESIGN.md](docs/DESIGN.md) for the full end-to-end architecture.
* **Technical Decisions**: See [docs/CHOICES.md](docs/CHOICES.md) for key architectural choices, database selection, and trade-offs.

### Project Structure Highlights
* `pipeline/` - Edge AI inference (YOLOv8 + tracking)
* `app/` - The Core FastAPI web server, database layers, and statistical models
* `tests/` - Comprehensive test coverage
* `dashboard.py` - Rich CLI user interface

---

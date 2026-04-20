#!/bin/bash
set -e

echo "============================================="
echo " Store Intelligence — Detection Pipeline"
echo "============================================="
echo ""

echo "Starting detection pipeline on all clips..."
python pipeline/detect.py \
  --clips ./clips \
  --store_id STORE_BLR_002 \
  --output ./events.jsonl

echo ""
echo "Detection complete. Events saved to events.jsonl"
echo ""
echo "Feeding events into API..."

python -c "
import json, httpx

events = [json.loads(l) for l in open('events.jsonl') if l.strip()]
print(f'Loaded {len(events)} events from events.jsonl')

total = 0
for i in range(0, len(events), 500):
    batch = events[i:i+500]
    r = httpx.post('http://localhost:8000/events/ingest', json=batch, timeout=30)
    resp = r.json()
    total += resp.get('accepted', 0)
    print(f'Batch {i//500 + 1}: accepted {resp[\"accepted\"]} events')

print(f'Total events ingested: {total}')
"

echo ""
echo "Done! API is now serving live metrics."

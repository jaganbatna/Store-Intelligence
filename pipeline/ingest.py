import json
import httpx
import os

print("Feeding events into API...")

if not os.path.exists('events.jsonl'):
    print("Error: events.jsonl not found. Run detection first.")
    exit(1)

events = [json.loads(l) for l in open('events.jsonl', encoding='utf-8') if l.strip()]
print(f'Loaded {len(events)} events from events.jsonl')

total = 0
for i in range(0, len(events), 500):
    batch = events[i:i+500]
    try:
        r = httpx.post('http://localhost:8000/events/ingest', json=batch, timeout=30)
        resp = r.json()
        accepted = resp.get('accepted', 0)
        total += accepted
        print(f'Batch {i//500 + 1}: accepted {accepted} events')
    except Exception as e:
        print(f"Failed to ingest batch {i//500 + 1}: {e}")

print(f'Total events ingested: {total}')
print("Done! API is now serving live metrics.")

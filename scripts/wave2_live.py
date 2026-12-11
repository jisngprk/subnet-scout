"""Capture each emission history once; reuse SN64 for sensitivity."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.metagraph import MetagraphClient

client = MetagraphClient()
result = {"checked_at": datetime.now(timezone.utc).isoformat(), "histories": {}}
for nid in (64, 95, 53, 2, 1):
    # Direct request: deliberately no automatic retry for this capture.
    response = client._client.get(f"{client.base_url}/api/v1/subnets/{nid}/emission-split/history")
    response.raise_for_status()
    body = response.json()
    assert body['ok']
    result['histories'][str(nid)] = body['data']
    Path('evidence/wave2-live.json').write_text(json.dumps(result, indent=2))
    latest = client._sorted_points(body['data'].get('points', []))[0]
    print(nid, latest['snapshot_date'], latest['total_usd_day'], flush=True)

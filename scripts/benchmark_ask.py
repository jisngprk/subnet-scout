"""Fresh process/cache per sample; ASGI HTTP request, live upstream, mock LLM."""
import json
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
import app.main as main
from app.agent import ScoutAgent
from app.metagraph import MetagraphClient
from app.providers import MockProvider

main._agent = ScoutAgent(metagraph=MetagraphClient(), provider=MockProvider())
started = time.perf_counter()
with TestClient(main.app) as client:
    startup_ms = round((time.perf_counter() - started) * 1000)
    started = time.perf_counter()
    response = client.post('/api/ask', json={'question': 'Which subnets offer decentralized LLM inference?'})
    wall_ms = round((time.perf_counter() - started) * 1000)
    response.raise_for_status()
    body = response.json()
    result = {'phase': sys.argv[1], 'startup_ms': startup_ms, 'wall_ms': wall_ms,
              'elapsed_ms': body['elapsed_ms'], 'registry_total': body['registry_total'],
              'citations': [c['netuid'] for c in body['citations']], 'provider': body['provider']}
    with open('evidence/wave2-benchmark.jsonl', 'a') as out:
        out.write(json.dumps(result) + '\n')
    print(json.dumps(result), flush=True)

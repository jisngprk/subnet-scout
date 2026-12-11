"""Evaluate the actual production rule function with scaled literals offline."""
import inspect
import json
import sys
import textwrap
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.metagraph import MetagraphClient, MetagraphError

capture = json.loads(Path('evidence/wave2-live.json').read_text())
source = textwrap.dedent(inspect.getsource(MetagraphClient.emission_trend))
rows = []
for nid, history in capture['histories'].items():
    client = object.__new__(MetagraphClient)
    client.emission_history = lambda _, h=history: h
    counts = []
    for factor in (0.5, 1, 2):
        scaled = source.replace('>= 0.05', f'>= {0.05 * factor}').replace('<= -0.20', f'<= {-0.20 * factor}').replace('<= -0.15', f'<= {-0.15 * factor}')
        namespace = {'MetagraphError': MetagraphError}
        exec(scaled, namespace)
        trend = namespace['emission_trend'](client, int(nid))
        counts.append(len(trend['anomalies']))
    row = {'netuid': int(nid), 'points': len(history['points']), 'half': counts[0], 'base': counts[1], 'double': counts[2]}
    rows.append(row)
    print(row)
Path('evidence/wave2-sensitivity.json').write_text(json.dumps({'source': 'wave2-live.json', 'rows': rows}, indent=2))

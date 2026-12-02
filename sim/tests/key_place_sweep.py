"""v53: can the car be sent to each key place (the markers on the map)? One planner call per place and start.

  python tests/key_place_sweep.py <start> [<start> ...]      start: default | strip | midblock | luxor
Nothing is driven: this asks the production planner (engine.planner.plan) for the trip a click on the marker
queues, from a standing start, and records whether a checked route came back, its length and the time it took.
"luxor" is the pose the car has after arriving at Luxor (a dead-end forecourt lane): every trip from there has
to back out first. Writes tests/results/key-place-sweep-<start>.json.
"""
import json, pickle, sys, time
from pathlib import Path
root = Path(__file__).parents[1]; sys.path.insert(0, str(root))
from engine.topology import RoadTopology
import engine.scene as sc, engine.planner as pl
from engine import places
from engine.test_starts import start as test_start

s = pickle.loads((root/'tests/results' / 'scene1-safe.pkl').read_bytes())
s.topology = RoadTopology(s.graph); s.forward = s.topology.forward
sc.get_scene = pl.get_scene = lambda a, b='safe': s
STARTS = {'luxor': dict(xy=[-112.2, -25.6], heading=-1.62, node_id='L67839', speed=0)}

def pose(name):
    if name in STARTS:
        return dict(STARTS[name], target_speed_mps=5.555556)
    return dict(test_start(s, None if name == 'default' else name), speed=0, target_speed_mps=5.555556)

keys = places.labels(s)
for name in sys.argv[1:] or ['default']:
    state, rows = pose(name), []
    for p in keys:
        stage = {**pl.stage('navigate_to'), 'source_clause': f"Take me to {p['full']}.", 'place_text': p['full'], 'place_role': 'destination',
                 'place_id': p['id'], 'notes': ['Chosen on the map.']}
        t = time.perf_counter()
        r = pl.plan(dict(scene=1, mode='safe', state=dict(state), stage=stage, remaining=60, elapsed=0))
        seconds = time.perf_counter()-t
        phases = r.get('phases') or ([dict(route=r['route'])] if r.get('route') else [])
        forward = phases[-1]['route'] if phases else None
        d = r.get('diagnostics') or {}
        rows.append(dict(id=p['id'], name=p['name'], kind=p['kind'], straight_m=round(((p['xy'][0]-state['xy'][0])**2+(p['xy'][1]-state['xy'][1])**2)**.5),
                         status=r['status'], found=r['status'] in ('ready', 'control'), seconds=round(seconds, 2),
                         route_m=round(forward['length']) if forward else None, backs_out=bool((r.get('reverse_assist') or {}).get('back_out')),
                         turns=(forward or {}).get('task_goal', {}).get('turns'), time_limited=d.get('time_limited'), attempts=d.get('detour_attempts'),
                         states=d.get('searched_states'), reason=r.get('reason', '')[:200]))
        print(json.dumps(rows[-1]), flush=True)
    found = [x for x in rows if x['found']]
    summary = dict(start=name, pose=state, places=len(rows), found=len(found), not_found=[x['name'] for x in rows if not x['found']],
                   longest_found_m=max((x['route_m'] or 0 for x in found), default=0),
                   slowest_found_s=max((x['seconds'] for x in found), default=0), rows=rows)
    (root/'tests/results' / f'key-place-sweep-{name}.json').write_text(json.dumps(summary, indent=1))
    print(json.dumps({k: v for k, v in summary.items() if k != 'rows'}))

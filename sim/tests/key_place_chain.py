"""v53: the key places one after the other, the way pins are clicked on the map: each trip starts where the last one ended.

The user's run of 2026-11-28 stopped being usable after its first destination: the trip to Luxor ends in a dead-end lane
and nothing could be planned from there. This asks the planner for a tour of all key places, twice: in the order of the
list (largest place first) and in a shuffled order (seed 20261128). One planner call per leg; nothing is driven. The pose
a leg starts from is the point where the planned route of the leg before it stops (its arrival point). A leg the planner
does not find leaves the car where it is, and the tour goes on to the next place.
    python tests/key_place_chain.py [start]      -> tests/results/key-place-chain-<start>.json
The route search stops on a time budget, so run it on an otherwise idle machine.
"""
import json, math, pickle, random, sys, time
from pathlib import Path
root = Path(__file__).parents[1]; sys.path.insert(0, str(root))
import numpy as np
import engine.scene as S, engine.planner as P
from engine.topology import RoadTopology
from engine.test_starts import start as test_start
from engine import places as PL
from engine.reversing import no_way_forward

name = sys.argv[1] if len(sys.argv) > 1 else 'strip'
scene = pickle.loads((root / 'tests/results' / 'scene1-safe.pkl').read_bytes())
scene.topology = RoadTopology(scene.graph); scene.forward = scene.topology.forward
S.get_scene = P.get_scene = lambda number, mode='safe': scene
keys = PL.labels(scene)

def stop_pose(result):
    """Where the car stands when the planned step is done: `completion_m` along the last route of the answer."""
    final = (result.get('phases') or [result])[-1]
    route = final['route']; p = np.asarray(route['points'], float)
    a = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    d = min(float(final.get('completion_m', a[-1])), float(a[-1]))
    at = lambda x: [float(np.interp(min(max(x, 0.), a[-1]), a, p[:, i])) for i in (0, 1)]
    here, back, front = at(d), at(d - .5), at(d + .5)
    if d + .5 > a[-1]: front = here
    node = next((s['node_id'] for s in route['segments'] if s['start'] - 1e-6 <= d <= s['end'] + 1e-6), route['segments'][-1]['node_id'])
    return dict(xy=here, heading=math.atan2(front[1] - back[1], front[0] - back[0]), node_id=node, speed=0, target_speed_mps=8)

def tour(order, label):
    state = dict(test_start(scene, name), target_speed_mps=8)
    legs = []
    for place in order:
        stage = {**P.stage('navigate_to'), 'source_clause': f"Take me to {place['full']}.", 'place_text': place['full'],
                 'place_role': 'destination', 'place_id': place['id'], 'notes': ['Chosen on the map.']}
        dead = no_way_forward(scene, state)
        t = time.perf_counter()
        try:
            r = P.plan(dict(scene=1, mode='safe', state=dict(state), stage=stage, remaining=30, elapsed=0))
        except Exception as error:          # a crash is a finding, not a missing row
            r = dict(status='crash', reason=repr(error))
        ok = r['status'] == 'ready' and (r.get('destination') or {}).get('id') == place['id']
        # Two key places can share an arrival point (a theatre inside a hotel): the car is then there already.
        there = r['status'] == 'control' and (r.get('reason') or '').startswith('Already at')
        phases = r.get('phases') or []
        total = sum(ph['route']['length'] if i < len(phases) - 1 else min(ph.get('completion_m', ph['route']['length']), ph['route']['length'])
                    for i, ph in enumerate(phases)) if phases else (r.get('route') or {}).get('length', 0)
        out = (r.get('reverse_assist') or {}).get('back_out') or {}
        legs.append(dict(to=place['name'], id=place['id'], from_lane=state.get('node_id'), from_state=dict(state), started_in_a_dead_end=dead,
                         status=r['status'], found=ok, already_there=there, backed_out_first=bool(out), back_out_m=out.get('length_m'),
                         back_out_intersections=out.get('intersections'), route_m=round(float(total or 0), 1),
                         seconds=round(time.perf_counter() - t, 2), reason=(r.get('reason') or '')[:220]))
        if ok:
            state = stop_pose(r)
        print(label, len(legs), legs[-1]['to'], legs[-1]['status'], legs[-1]['route_m'], legs[-1]['seconds'], flush=True)
    found = [x for x in legs if x['found']]
    backs = sorted(x['back_out_m'] for x in legs if x['backed_out_first'])
    return dict(order=label, legs=len(legs), found=len(found), already_there=sum(x['already_there'] for x in legs),
                not_found=[dict(to=x['to'], from_lane=x['from_lane'], reason=x['reason']) for x in legs if not x['found'] and not x['already_there']],
                started_in_a_dead_end=sum(x['started_in_a_dead_end'] for x in legs), backed_out_first=sum(x['backed_out_first'] for x in legs),
                back_out_m=dict(shortest=backs[0], median=backs[len(backs) // 2], longest=backs[-1]) if backs else None,
                back_out_intersections={str(n): sum(1 for x in legs if x['back_out_intersections'] == n) for n in sorted({x['back_out_intersections'] for x in legs if x['backed_out_first']})},
                total_km=round(sum(x['route_m'] for x in found) / 1000, 1), longest_m=round(max((x['route_m'] for x in found), default=0)),
                slowest_plan_s=max(x['seconds'] for x in legs), total_plan_s=round(sum(x['seconds'] for x in legs), 1), rows=legs)

shuffled = list(keys); random.Random(20261128).shuffle(shuffled)
report = dict(start=name, places=len(keys), tours=[tour(keys, 'largest first'), tour(shuffled, 'shuffled, seed 20261128')])
(root / 'tests/results' / f'key-place-chain-{name}.json').write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
print(json.dumps([{k: v for k, v in t.items() if k != 'rows'} for t in report['tours']], ensure_ascii=False, indent=1))

"""v52: from one start pose, which entries of the destination list does the planner find a checked route to?

One planner call per entry, with the same step the page queues (tests/destinations_unit.py, stage). Nothing is driven:
this measures the route search only (found or not, route length, time). Entries can be split over several processes.
    python tests/destination_sweep.py strip 0 4      -> tests/results/destination-sweep-strip.part0of4.json   (parts 0..3)
    python tests/destination_sweep.py strip merge    -> tests/results/destination-sweep-strip.json (rows + summary)
"""
import json, math, pickle, sys, time
from pathlib import Path
root = Path(__file__).parents[1]; sys.path.insert(0, str(root))
name = sys.argv[1]
out = root / 'tests/results'

if len(sys.argv) > 2 and sys.argv[2] == 'merge':
    rows = []
    for f in sorted(out.glob(f'destination-sweep-{name}.part*.json')):
        rows += json.loads(f.read_text(encoding='utf-8'))
    rows.sort(key=lambda r: r['straight_m'])
    bands = [(0, 500), (500, 1000), (1000, 2000), (2000, 3000), (3000, 5000), (5000, 1e9)]
    def band(lo, hi):
        part = [r for r in rows if lo <= r['straight_m'] < hi]
        found = [r for r in part if r['status'] in ('ready', 'control')]
        return dict(straight_m=f'{lo}-{hi if hi < 1e9 else "more"}', entries=len(part), found=len(found),
                    median_route_m=round(sorted(r['route_m'] for r in found)[len(found) // 2]) if found else None,
                    median_plan_s=round(sorted(r['seconds'] for r in part)[len(part) // 2], 2) if part else None)
    found = [r for r in rows if r['status'] in ('ready', 'control')]
    kinds = {}
    for r in rows:
        k = kinds.setdefault(r['kind'], [0, 0]); k[0] += 1; k[1] += r['status'] in ('ready', 'control')
    summary = dict(start=name, entries=len(rows), found=len(found), not_found=len(rows) - len(found),
                   longest_route_m=round(max((r['route_m'] for r in found), default=0)),
                   total_plan_s=round(sum(r['seconds'] for r in rows)), bands=[band(*b) for b in bands],
                   by_kind={k: dict(entries=v[0], found=v[1]) for k, v in sorted(kinds.items())},
                   reasons_not_found=sorted({r['reason'][:60] for r in rows if r['status'] not in ('ready', 'control')})[:8])
    (out / f'destination-sweep-{name}.json').write_text(json.dumps(dict(summary=summary, rows=rows), ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False))
    sys.exit(0)

part, parts = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 3 else (0, 1)
import engine.scene as S, engine.planner as P
from engine.topology import RoadTopology
from engine.test_starts import start as test_start
from engine import places as PL
cache = out / 'scene1-safe.pkl'
if cache.exists():
    scene = pickle.loads(cache.read_bytes()); scene.topology = RoadTopology(scene.graph); scene.forward = scene.topology.forward
    S.get_scene = P.get_scene = lambda number, mode='safe': scene
else:
    scene = S.get_scene(1, 'safe')
state = dict(test_start(scene, name), target_speed_mps=8)
listed = sorted(PL.catalog(scene), key=lambda c: (math.dist(c['xy'], state['xy']), c['id']))
rows = []
for i, c in enumerate(listed):
    if i % parts != part:
        continue
    st = dict(action='navigate_to', source_clause=f'Take me to {c["name"]}.', trigger='now', trigger_text='', trigger_value=None,
              target_text='', lane_reference='none', lane_number=None, completion_text='', constraints=[], travel_distance_m=None,
              stop_at_end=False, target_speed_mps=None, place_text=c['name'], place_role='destination', place_id=c['id'])
    t = time.perf_counter()
    try:
        r = P.plan(dict(scene=1, mode='safe', state=state, stage=st, remaining=20, elapsed=0))
    except Exception as e:      # a crash is a finding, not a missing row
        r = dict(status='crash', reason=repr(e))
    goal = (r.get('route') or {}).get('task_goal') or {}
    rows.append(dict(id=c['id'], name=c['name'], kind=c['kind'], near=c.get('near'), straight_m=round(math.dist(c['xy'], state['xy'])),
                     status=r['status'], route_m=round((r.get('route') or {}).get('length', 0), 1), seconds=round(time.perf_counter() - t, 2),
                     turns=goal.get('turns'), lane_changes=goal.get('preparatory_lane_changes'), uturn=bool(goal.get('uturn')),
                     arrived_id=(r.get('destination') or {}).get('id'), reason=(r.get('reason') or '')[:200]))
    if len(rows) % 20 == 0:     # kept as it goes, so an interrupted part still shows what it measured
        (out / f'destination-sweep-{name}.part{part}of{parts}.json').write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8')
        print(part, len(rows), sum(x['status'] == 'ready' for x in rows), flush=True)
(out / f'destination-sweep-{name}.part{part}of{parts}.json').write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8')
print(json.dumps(dict(part=part, rows=len(rows), ready=sum(x['status'] == 'ready' for x in rows))))

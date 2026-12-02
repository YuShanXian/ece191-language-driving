"""v53: after arriving at a place, can the car leave again?

For every arrival point of every place of the destination list (engine/places-las-vegas.json): the car stands there,
facing along the lane. Either the road goes on (something can be reached by driving forward, lane changes included), or
the arrival point is in a dead end; then a checked way to back out must exist (reversing.back_out, accepted by the
production validator). No route is searched and nothing is driven.
    python tests/arrival_exit_survey.py        -> tests/results/arrival-exit-survey.json
"""
import collections, json, pickle, sys
from pathlib import Path
root = Path(__file__).parents[1]; sys.path.insert(0, str(root))
from engine.topology import RoadTopology
from engine.geometry import tangent
from engine.safety import validate_route
from engine import places as PL
import engine.reversing as rv

scene = pickle.loads((root / 'tests/results' / 'scene1-safe.pkl').read_bytes())
scene.topology = RoadTopology(scene.graph); scene.forward = scene.topology.forward
key_ids = {p['id'] for p in PL.labels(scene)}
by_id = PL.index()['by_id']
listed = {c['id'] for c in PL.catalog(scene)}

def leaves(lane, offset):
    """'road goes on', or how the car gets out of the dead end, or None."""
    line = scene.nodes[lane].baseline; q = line.interpolate(float(offset))
    state = dict(xy=[q.x, q.y], heading=tangent(line, (q.x, q.y)), node_id=lane, speed=0)
    if not rv.no_way_forward(scene, state):
        return dict(how='the road goes on')
    for way in rv.back_out(scene, state):
        try:
            way = validate_route(scene, way, 'reverse', way['length'])
        except ValueError:
            continue
        return dict(how='backs out', length_m=way['back_out']['length_m'], intersections=way['back_out']['intersections'], entry=way['back_out']['entry_kind'])
    return None

points, memo = [], {}
for pid in sorted(listed):
    for a in by_id[pid]['arrivals']:
        if a['lane'] not in scene.nodes:
            continue
        k = (a['lane'], round(a['offset'], 1))
        if k not in memo:
            memo[k] = leaves(a['lane'], a['offset'])
        points.append(dict(id=pid, name=by_id[pid]['name'], key=pid in key_ids, lane=a['lane'], offset=round(a['offset'], 1), leaves=memo[k]))

def tally(rows):
    places = collections.defaultdict(list)
    for r in rows: places[r['id']].append(r)
    stuck_points = [r for r in rows if not r['leaves']]
    return dict(places=len(places), arrival_points=len(rows),
                road_goes_on=sum(1 for r in rows if r['leaves'] and r['leaves']['how'] == 'the road goes on'),
                in_a_dead_end_with_a_way_out=sum(1 for r in rows if r['leaves'] and r['leaves']['how'] == 'backs out'),
                in_a_dead_end_without=len(stuck_points),
                places_with_a_point_without=sorted({r['name'] for r in stuck_points}),
                places_where_every_point_is_without=sorted({rs[0]['name'] for rs in places.values() if all(not r['leaves'] for r in rs)}),
                lanes_without=sorted({r['lane'] for r in stuck_points}))

def ways(rows):
    """How far the car backs out, and across how many intersections, over the arrival points that are in a dead end."""
    backs = sorted((r['leaves'] for r in rows if r['leaves'] and r['leaves']['how'] == 'backs out'), key=lambda b: b['length_m'])
    if not backs:
        return None
    return dict(shortest_m=backs[0]['length_m'], median_m=backs[len(backs) // 2]['length_m'], longest_m=backs[-1]['length_m'],
                over_100_m=sum(b['length_m'] > 100 for b in backs),
                intersections={n: c for n, c in sorted(collections.Counter(str(b['intersections']) for b in backs).items())})

# A way out here ends on a lane from which the road network can be reached by driving forward (reversing.back_out).
report = dict(all_places=tally(points), key_places=tally([r for r in points if r['key']]),
              back_out=dict(all_places=ways(points), key_places=ways([r for r in points if r['key']])),
              rows=points)
(root / 'tests/results' / 'arrival-exit-survey.json').write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
print(json.dumps({k: v for k, v in report.items() if k != 'rows'}, indent=1, ensure_ascii=False))

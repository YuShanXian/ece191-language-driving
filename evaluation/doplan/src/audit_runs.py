"""Independent footprint audit of saved drives (the complete records run_planner.mjs keeps with FULL_DIR).

The same rules as sim/tests/independent_audit.py applies to the engine's own regression drives, taken from
that file, but reported per drive instead of stopping at the first failure, because these drives are an evaluation, not a gate:
- at every motion sample the car body (4.8 m x 2.0 m, built here from the driven pose) must lie on mapped lane surface;
- on the one permitted U-turn connector of a route, its mapped U-turn surface also counts;
- during a declared late merge the mapped intersection polygons also count, and the body may not be over an opposing lane;
- a reverse may not newly enter an intersection or crosswalk, and automatic reverse happens only at a dead end.
One thing differs from the engine's fixtures: these drives start where the recorded car was, which need not be on a mapped lane
(a forecourt, a shoulder, half way through its own lane change). Samples before the body is first fully on mapped surface are
counted apart as "start off the lanes" and are not a violation by our drive; anything after that is.

usage: audit_runs.py <dir of <id>.json records>   -> results/audit-<dir name>.json + one summary line
"""
import json, math, sys
from pathlib import Path
import numpy as np
from shapely.geometry import Polygon, Point
from shapely.prepared import prep
from shapely.ops import unary_union
from common import EVAL, scene

s = scene()
native = unary_union([s.nodes[k].polygon for k in s.graph.native_ids]).buffer(.05)
normal = prep(native)
merging = prep(unary_union([native, *s.graph.junction_shapes]).buffer(.05))


def body(xy, h):
    c, d = math.cos(h), math.sin(h)
    return Polygon([(xy[0] + dx * c - dy * d, xy[1] + dx * d + dy * c) for dx, dy in [(2.4, 1), (2.4, -1), (-2.4, -1), (-2.4, 1)]])


def uturn_key(route, action):
    goal = route.get('task_goal') or {}
    if goal.get('kind') in ('detour', 'destination'): return goal.get('uturn')
    return route.get('authorized_maneuver') if action == 'u_turn' else None


def dead_end(state):
    k, o = s.locate(state); left = 0.
    while True:
        n = s.nodes[k]; left += n.baseline.length - o
        if left > 61: return False
        nxt = s.topology.forward.get(k) or []
        if s.topology.by_lane.get(k): return False
        if not nxt: return True
        k, o = nxt[0], 0.


def reverse_hits(points):
    areas = list(s.graph.junction_shapes) + list(getattr(s.graph, 'crosswalk_shapes', []))
    pts = np.asarray(points, float); d = np.r_[0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T))]
    t = np.r_[np.arange(0, d[-1], .5), d[-1]]; xy = np.column_stack([np.interp(t, d, pts[:, i]) for i in (0, 1)])
    g = np.gradient(xy, axis=0); hd = np.arctan2(g[:, 1], g[:, 0]) + math.pi
    touched = {i for i, a in enumerate(areas) if a.intersects(body(xy[0], hd[0]))}
    return [i for i, a in enumerate(areas) if i not in touched and any(a.intersects(body(p, h)) for p, h in zip(xy[1:], hd[1:]))]


def audit(data):
    phases_of = lambda r: r['response'].get('phases') or [{'route': r['response'].get('route')}]
    turn_ids = set(); problems = []
    for r in data['requests']:
        if r['response'].get('status') != 'ready': continue
        action = r['request']['stage']['action']
        for phase in phases_of(r):
            route = phase.get('route') or {}
            key = uturn_key(route, action)
            if key: turn_ids.add(key)
            if route.get('reverse') and reverse_hits(route['points']): problems.append('reverse backs into an intersection or crosswalk')
        if r['response'].get('reverse_assist') and not dead_end(r['request']['state']): problems.append('automatic reverse away from a dead end')
    for key in turn_ids:
        proof = s.graph.safe_uturns[key]; n = s.nodes[proof['source']]
        if n.lane_index != min(x.lane_index for x in s.graph.lane_groups[n.lane_group]): problems.append('U-turn not from the innermost lane')
    exceptional = prep(unary_union([native, *[s.graph.uturn_surfaces[k] for k in turn_ids]]))
    installed = [e for e in data['events'] if e['type'] == 'route_installed']
    records = {str(r['id']): r for r in data['requests']}
    event_index = -1; active_route = None; phase_count = {}
    outside = []; opposing = []; on_map_yet = False; start_off = 0
    for sample in data['motion_samples']:
        while event_index + 1 < len(installed) and installed[event_index + 1]['sim_time'] <= sample['time'] + .0001:
            event_index += 1; rid = installed[event_index]['request_id']; response = records[rid]['response']
            phase_count[rid] = phase_count.get(rid, -1) + 1
            phases = response.get('phases') or []; k = phase_count[rid]
            active_route = phases[k]['route'] if k < len(phases) else response['route']
        active_action = records[installed[event_index]['request_id']]['request']['stage']['action'] if active_route else None
        key = uturn_key(active_route or {}, active_action)
        segment = next((x for x in (active_route or {}).get('segments', []) if x['node_id'] == key), None)
        use_exception = bool(active_route and active_route.get('safety', {}).get('uturn') and segment and segment['start'] - 2.5 <= sample['distance'] <= segment['end'] + 2.5)
        in_merge = bool(active_route and any(p.get('kind') == 'merge' and p['start'] - .1 <= sample['distance'] <= p['end'] + 2.5
                                             for p in active_route.get('preparations') or []))
        surface = exceptional if use_exception else (merging if in_merge else normal)
        shape = body(sample['xy'], sample['heading'])
        if in_merge:
            for i in s.tree.query(shape, predicate='intersects'):
                other = s.nodes[s.keys[int(i)]]
                if other.kind != 'lane' or not other.polygon.intersects(shape): continue
                at = other.baseline.project(Point(sample['xy']))
                c = other.baseline.interpolate(max(0., at - .5)); d = other.baseline.interpolate(min(other.baseline.length, at + .5))
                lane_h = math.atan2(d.y - c.y, d.x - c.x)
                if abs(math.atan2(math.sin(lane_h - sample['heading']), math.cos(lane_h - sample['heading']))) > math.radians(120):
                    opposing.append(dict(time=round(sample['time'], 2), lane=other.key))
        if surface.covers(shape): on_map_yet = True
        elif not on_map_yet: start_off += 1
        else: outside.append(dict(time=round(sample['time'], 2), node=sample['node_id'], xy=[round(v, 2) for v in sample['xy']],
                                  uncovered_m2=round(shape.difference(native).area, 3)))
    return dict(samples=len(data['motion_samples']), start_off_lane_samples=start_off, never_on_lanes=not on_map_yet and bool(data['motion_samples']),
                outside=len(outside), outside_first=outside[:3], outside_worst_m2=max((o['uncovered_m2'] for o in outside), default=0.),
                opposing_in_merge=len(opposing), other_problems=problems, uturn_ids=sorted(turn_ids),
                merges=sum(1 for r in data['requests'] if r['response'].get('status') == 'ready' and any(p.get('kind') == 'merge'
                           for ph in phases_of(r) for p in ((ph.get('route') or {}).get('preparations') or []))))


def main(folder):
    folder = Path(folder); rows = []
    for path in sorted(folder.glob('*.json')):
        data = json.loads(path.read_text(encoding='utf-8'))
        rows.append(dict(id=path.stem, **audit(data)))
    bad = [r for r in rows if r['outside'] or r['opposing_in_merge'] or r['other_problems']]
    out = EVAL / f'results/audit-{folder.name}.json'
    out.write_text(json.dumps(dict(drives=len(rows), samples=sum(r['samples'] for r in rows), drives_with_a_violation=len(bad), rows=rows), indent=1), encoding='utf-8')
    print(json.dumps(dict(drives=len(rows), footprints=sum(r['samples'] for r in rows), drives_with_a_violation=len(bad),
                          start_off_the_lanes=sum(1 for r in rows if r['start_off_lane_samples']), never_on_lanes=sum(1 for r in rows if r['never_on_lanes']),
                          drives_with_a_merge=sum(1 for r in rows if r['merges']), drives_with_a_uturn=sum(1 for r in rows if r['uturn_ids']))))
    for r in bad:
        print(' ', r['id'], 'outside', r['outside'], 'worst m2', r['outside_worst_m2'], 'opposing', r['opposing_in_merge'], r['other_problems'], r['outside_first'][:1])


if __name__ == '__main__':
    main(sys.argv[1])

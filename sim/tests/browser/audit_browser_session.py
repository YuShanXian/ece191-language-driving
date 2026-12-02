"""Audit one browser session of a running server from the service's own trace, independently of what the page showed.

Reads events.jsonl and requests/*.json of the trace folder (DEMO_TRACE_ROOT, default logs/ at the repository root; AUDIT_TRACE
names another folder of the same layout): server.cjs writes every browser event and every planner answer there. Also reads the
map (tests/results/scene1-safe.pkl, topology rebuilt; build it with tests/build_scene_cache.py 1) and the places file. For the session that holds the first
"queued" event inside the given time window it checks:
  order        every instruction ends in the expected state, in the expected order, and none starts before the one before it ended
  path         every recorded pose of an instruction, once its route is installed, lies on that route (0.35 m)
  footprint    the 4.8 m x 2.0 m body at every recorded pose is inside mapped space: lanes and connectors; mapped intersection
               area only inside a late merge the route declares; a U-turn surface only inside the one U-turn the route declares
  continuity   the page counted no position jump, and no two consecutive poses are further apart than the car can drive
  lane change  ends in the adjacent lane on the requested side of the lane it started in
  destination  the car stands still on an arrival lane of the place (engine/places-las-vegas.json), within 1.5 m of that lane's
               arrival point; a step chosen from the destination list or on the map arrives at the very id that was sent
  back-out     (v53) a reverse that crosses an intersection is allowed only out of a dead end: from the pose it was planned at
               nothing can be reached by driving on (own test, lane changes included); the route is the map's own lanes and
               connectors; and where the car then stands, its whole body is clear of every intersection and crosswalk.
               Any other reverse must not newly touch an intersection or crosswalk at any recorded pose.
  validator    the production validator (engine.safety.validate_route) accepts every installed route again, read back from the trace
  continuous   the page reports its state every 5 s; a gap of more than 8 s means the browser had put the page to sleep (pane
               hidden, window covered). Such a run is audited all the same, but it is not a continuous drive and does not pass.
Recorded poses are the 5 s telemetry, the start and end of every sub-step, the end of every instruction and the path samples the
page keeps for each instruction. This is not the dense simulation audit of tests/independent_audit.py.

usage:  python sim/tests/browser/audit_browser_session.py <from-utc> <to-utc> <expected> <out.json> [note] [not-counted]
   expected: action:status in order, e.g. lane_change_right:completed,navigate_to:cancelled,navigate_to:completed
   The run is the page session of the first instruction queued in the time window, from its last scene load to <to-utc>.
   not-counted: an attempt kept as evidence only (the note says why); it is audited, and "passed" stays false.
   Exit code 0 when no check failed and, for a counted run, the drive was continuous.
"""
import copy, json, math, os, pickle, sys
from datetime import datetime, timezone
from pathlib import Path
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.prepared import prep

root = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(root))          # sim/
repo = root.parent
trace = Path(os.environ['AUDIT_TRACE']) if os.environ.get('AUDIT_TRACE') else repo / os.environ.get('DEMO_TRACE_ROOT', 'logs')
t0, t1, expected, out = sys.argv[1:5]
note = sys.argv[5] if len(sys.argv) > 5 else None
counted = not (len(sys.argv) > 6 and sys.argv[6] == 'not-counted')    # an attempt kept as evidence only: its note says why
expected = [tuple(x.split(':')) for x in expected.split(',')]
def when(text):
    """A trace time, or a time given on the command line: UTC, whether or not it ends in Z."""
    t = datetime.fromisoformat(text.replace('Z', '+00:00'))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
TERMINAL = {'completed', 'applied', 'timed_out', 'blocked', 'error', 'unsupported', 'cancelled', 'skipped'}

events = [json.loads(x) for x in (trace / 'events.jsonl').read_text(encoding='utf-8').splitlines() if x.strip()]
window = [e for e in events if when(t0) <= when(e['time']) <= when(t1)]
session = next(e['session_id'] for e in window if e['type'] == 'queued')
first = next(e for e in window if e['type'] == 'queued')
# one page keeps one session id across "Reset scene": the run starts at the last scene load before its first instruction
loaded = [e for e in events if e['type'] == 'scene_loaded' and e.get('session_id') == session and when(e['time']) <= when(first['time'])]
begin = when(loaded[-1]['time']) if loaded else when(t0)
mine = sorted((e for e in events if e.get('session_id') == session and begin <= when(e['time']) <= when(t1)), key=lambda e: when(e['time']))
assert {e.get('client_release') for e in mine} == {'v53'}, 'not a v53 page'
assert {e.get('scene') for e in mine} == {1} and {e.get('mode') for e in mine} == {'safe'}

scene = pickle.loads((root / 'tests/results/scene1-safe.pkl').read_bytes())
from engine.topology import RoadTopology
from engine.safety import validate_route
scene.topology = RoadTopology(scene.graph); scene.forward = scene.topology.forward
native = unary_union([scene.nodes[k].polygon for k in scene.graph.native_ids]).buffer(.05)
normal = prep(native)
merging = prep(unary_union([native, *scene.graph.junction_shapes]).buffer(.05))
places = json.loads((root / 'engine/places-las-vegas.json').read_text(encoding='utf-8'))
places = {p['id']: p for p in (places['places'] if isinstance(places, dict) else places)}

def body(xy, h):
    c, s = math.cos(h), math.sin(h)
    return Polygon([(xy[0] + dx * c - dy * s, xy[1] + dx * s + dy * c) for dx, dy in [(2.4, 1), (2.4, -1), (-2.4, -1), (-2.4, 1)]])

def answer(request_id):
    return json.loads((trace / 'requests' / (request_id + '.json')).read_text(encoding='utf-8'))

def uturn_key(route, action):
    goal = route.get('task_goal') or {}
    if goal.get('kind') in ('detour', 'destination'): return goal.get('uturn')
    return route.get('authorized_maneuver') if action == 'u_turn' else None

# v53: intersections and crosswalks, for the one reverse that may cross an intersection (out of a dead end)
no_reverse = list(scene.graph.junction_shapes) + list(getattr(scene.graph, 'crosswalk_shapes', []))

def touched(state, grow=0.):
    shape = body(state['xy'], state['heading']).buffer(grow) if grow else body(state['xy'], state['heading'])
    return {i for i, a in enumerate(no_reverse) if a.intersects(shape)}

def raw_steps(k):
    """The map's own connections out of a lane or connector, from the raw graph and not from the planner: what it runs on
    into, and the lanes beside it. A U-turn connector that safe mode forbids is not a connection."""
    ok = lambda o: o in scene.nodes and o not in scene.graph.disallowed_uturns and (o in scene.graph.native_ids or o in scene.graph.safe_uturns)
    return [(o, r != 'forward') for o, r in scene.graph.edges.get(k, {}).items() if r in ('forward', 'left', 'right') and ok(o)]

def leads_nowhere():
    """Own reckoning: the lanes and connectors from which driving on never gets back to the road network (the largest
    set of lanes that can all be driven to from one another)."""
    out = {k: [o for o, _ in raw_steps(k)] for k in scene.nodes if k not in scene.graph.disallowed_uturns}; back = {}
    for a, bs in out.items():
        for b in bs: back.setdefault(b, []).append(a)
    order, seen = [], set()
    for first in out:
        if first in seen: continue
        seen.add(first); stack = [(first, iter(out[first]))]
        while stack:
            k, rest = stack[-1]
            for o in rest:
                if o not in seen:
                    seen.add(o); stack.append((o, iter(out.get(o, [])))); break
            else:
                order.append(k); stack.pop()
    network, placed = [], set()
    for first in reversed(order):
        if first in placed: continue
        placed.add(first); members, stack = [], [first]
        while stack:
            k = stack.pop(); members.append(k)
            for o in back.get(k, []):
                if o not in placed:
                    placed.add(o); stack.append(o)
        if len(members) > len(network): network = members
    leads, stack = set(network), list(network)
    while stack:
        for o in back.get(stack.pop(), []):
            if o not in leads:
                leads.add(o); stack.append(o)
    return frozenset(out) - leads

nowhere = leads_nowhere()

def nothing_ahead(state, reach=400.):
    """Own test, not the planner's: the car's lane leads nowhere, and everything that can still be driven to from the car
    ends within `reach` metres."""
    import heapq
    k, o = scene.locate(state)
    if k not in nowhere: return False
    begins, heap = {k: -o}, [(-o, k)]
    while heap:
        far, k = heapq.heappop(heap)
        if far > begins[k]: continue
        end = far + scene.nodes[k].baseline.length
        if end > reach: return False
        for other, beside in raw_steps(k):
            value = far if beside else end
            if value < begins.get(other, math.inf):
                begins[other] = value; heapq.heappush(heap, (value, other))
    return True

findings, report, poses_checked, worst_off, compared = [], [], 0, 0., 0
ids = []
for e in mine:
    if e['type'] == 'activated' and e['stage_id'] not in ids: ids.append(e['stage_id'])
previous_end = None
for stage_id in ids:
    own = [e for e in mine if e.get('stage_id') == stage_id]
    activated = next(e for e in own if e['type'] == 'activated')
    end = next((e for e in own if e['type'] in TERMINAL), None)
    action = activated['action']
    item = dict(id=stage_id, action=action, activated=activated['time'], status=end['type'] if end else 'not finished', finished=end and end['time'])
    queued = next((e for e in mine if e['type'] == 'queued' and stage_id in (e.get('added_stage_ids') or [])), None)
    if queued:
        item.update(queued=queued['time'], label=queued['stages'][queued['added_stage_ids'].index(stage_id)]['source_clause'], wait_limit_s=queued.get('timeout'))
    if previous_end and when(activated['time']) < when(previous_end):
        findings.append(dict(kind='started before the instruction before it ended', id=stage_id))
    previous_end = end['time'] if end else previous_end
    installs = [e for e in own if e['type'] == 'route_installed']
    routes = []
    for e in installs:
        record = answer(e['request_id']); result = record['result']
        phases, k = result.get('phases') or [], e.get('phase') or 0
        route = phases[k]['route'] if k < len(phases) else result['route']
        if not phases:
            try: validate_route(scene, copy.deepcopy(route), result.get('action', 'keep_lane'), result.get('completion_m', 0))
            except Exception as error: findings.append(dict(kind='the production validator rejects the installed route', id=stage_id, error=str(error)[:300]))
        else:
            # v53: a two-part answer (reverse first, then the maneuver) is validated part by part while the planner builds
            # it. Here each installed part is put to the production validator once more: the reverse as a reverse over its
            # whole length, the forward part as the instruction's own action.
            part = phases[k] if k < len(phases) else {}
            wanted = 'reverse' if route.get('reverse') else ((route.get('task_goal') or {}).get('action') or result.get('action') or record['request']['stage']['action'])
            try: validate_route(scene, copy.deepcopy(route), wanted, route['length'] if route.get('reverse') else part.get('completion_m', 0))
            except Exception as error: findings.append(dict(kind='the production validator rejects the installed route', id=stage_id, phase=k, error=str(error)[:300]))
        routes.append(dict(time=when(e['time']), route=route, line=LineString(route['points']), result=result, request=record['request']))
        # v53: a reverse. Out of a dead end it may cross the intersection behind (declared: route.back_out); nowhere else.
        if route.get('reverse'):
            leaving = [x for x in own if x.get('state') and 'heading' in x['state'] and when(x['time']) >= when(e['time'])]
            finished = next((x for x in leaving if x['type'] in TERMINAL or (x['type'] == 'route_installed' and x is not e)), None)
            during = leaving[:leaving.index(finished) + 1] if finished else leaving
            at_start = touched(record['request']['state'])
            if route.get('back_out'):
                keys = [x['node_id'] for x in route['segments']]
                info = dict(entry=route['back_out']['entry'], entry_kind=route['back_out']['entry_kind'], length_m=route['back_out']['length_m'],
                            intersections=route['back_out'].get('intersections'), lanes=keys, nothing_ahead=nothing_ahead(record['request']['state']),
                            native=all(k in scene.graph.native_ids for k in keys), ends_on_a_lane=scene.nodes[keys[-1]].kind == 'lane')
                # each piece is a mapped connection driven backward; a lane passed on the way leads nowhere itself or is
                # too short to stand on; the lane it stops on leads back to the road network
                info['mapped_connections'] = all(scene.graph.edges.get(b, {}).get(a) == 'forward' for a, b in zip(keys, keys[1:]))
                inner = [k for k in keys[1:-1] if scene.nodes[k].kind == 'lane']
                info['passes_no_lane_it_could_stop_on'] = all(k in nowhere or scene.nodes[k].baseline.length < 8 for k in inner)
                info['stops_where_the_road_leads_back'] = keys[-1] not in nowhere
                stop = during[-1]['state'] if during else None
                info['stopped_clear'] = bool(stop) and stop.get('speed', 1) <= .05 and not touched(stop, .25)
                info['stopped_at'] = stop and [round(v, 2) for v in stop['xy']]
                item.setdefault('back_outs', []).append(info)
                if action in ('lane_change_left', 'lane_change_right', 'select_lane') or not (
                        info['nothing_ahead'] and info['native'] and info['ends_on_a_lane'] and info['stopped_clear'] and info['mapped_connections']
                        and info['passes_no_lane_it_could_stop_on'] and info['stops_where_the_road_leads_back']):
                    findings.append(dict(kind='a back-out that does not meet its conditions', id=stage_id, **info))
            else:
                entered = [x['type'] for x in during if touched(x['state']) - at_start]
                item.setdefault('reverses', []).append(dict(length_m=round(route['length'], 2), limited=route.get('reverse_limited')))
                if entered: findings.append(dict(kind='a reverse entered an intersection or crosswalk', id=stage_id, at=entered[:3]))
    if routes:
        last = routes[-1]
        # installed_route_m is the whole installed path: for a lane change or a turn it includes the road followed afterwards
        item.update(plan=last['result'].get('reason'), installed_route_m=round(last['route']['length'], 1), planning_ms=last['result'].get('planning_ms'),
                    label=item.get('label') or last['request']['stage'].get('source_clause'))
    # every pose the trace holds for this instruction
    timed = [(when(e['time']), e['state'], e['type']) for e in own if e.get('state') and e['type'] != 'queued']
    samples = [(None, s, 'path sample ' + str(s.get('phase'))) for s in ((end or {}).get('journey') or {}).get('samples', [])]
    off = 0.
    for at, state, what in timed + samples:
        if 'heading' not in state: continue
        active = None
        if at is not None:
            active = next((r for r in reversed(routes) if r['time'] <= at), None)
        elif routes and state.get('phase') in ('approaching', 'executing'):
            active = min(routes, key=lambda r: r['line'].distance(Point(state['xy'])))
        surface, here = normal, Point(state['xy'])
        if active:
            compared += 1
            d = active['line'].project(here); gap = active['line'].distance(here); off = max(off, gap)
            if gap > .35: findings.append(dict(kind='pose off the installed route', id=stage_id, what=what, gap_m=round(gap, 2), xy=state['xy']))
            route = active['route']; key = uturn_key(route, action)
            segment = next((x for x in route.get('segments', []) if key and x['node_id'] == key), None)
            if segment and segment['start'] - 2.5 <= d <= segment['end'] + 2.5:
                surface = prep(unary_union([native, scene.graph.uturn_surfaces[key]]))
            elif any(p.get('kind') == 'merge' and p['start'] - .1 <= d <= p['end'] + 2.5 for p in route.get('preparations') or []):
                surface = merging
        if not surface.covers(body(state['xy'], state['heading'])):
            findings.append(dict(kind='body outside mapped space', id=stage_id, what=what, xy=state['xy']))
        poses_checked += 1
    item.update(poses=len(timed) + len(samples), max_off_route_m=round(off, 3)); worst_off = max(worst_off, off)
    if end and end['type'] == 'completed' and action in ('lane_change_left', 'lane_change_right'):
        a, b = scene.nodes[scene.locate(activated['state'])[0]], scene.nodes[scene.locate(end['state'])[0]]
        along = a.baseline.project(Point(end['state']['xy'])); p, q = a.baseline.interpolate(max(0., along - .5)), a.baseline.interpolate(min(a.baseline.length, along + .5))
        # lateral offset of where the car ended from the lane it started in: positive to the left of that lane's direction
        side = ((q.x - p.x) * (end['state']['xy'][1] - p.y) - (q.y - p.y) * (end['state']['xy'][0] - p.x)) / math.hypot(q.x - p.x, q.y - p.y)
        want = -1 if action == 'lane_change_right' else 1
        same_road = a.lane_group == b.lane_group
        item['lane_change'] = dict(from_lane=a.key, to_lane=b.key, lateral_m=round(side, 2), same_lane_group=same_road,
                                   lane_index=[a.lane_index, b.lane_index] if same_road else None)
        if not (2.4 <= side * want <= 4.6) or a.key == b.key or (same_road and b.lane_index - a.lane_index != -want):
            findings.append(dict(kind='lane change did not end in the adjacent lane on the requested side', id=stage_id, **item['lane_change']))
    if end and end['type'] == 'completed' and action == 'navigate_to':
        last = routes[-1]; destination = last['result']['destination']; goal = last['route']['task_goal']
        place = places[destination['id']]; sent = last['request']['stage'].get('place_id')
        arrival = [x for x in place['arrivals'] if x['lane'] == goal['target_lane']]
        lane = scene.nodes[goal['target_lane']]
        gap = min((lane.baseline.interpolate(x['offset']).distance(Point(end['state']['xy'])) for x in arrival), default=None)
        chosen = ' '.join(last['request']['stage'].get('notes') or [])
        item['destination'] = dict(place=place['name'], id=place['id'], sent_by_the_list=sent, arrival_lane=goal['target_lane'], lane_mph=destination.get('mph'),
                                   chosen='on the map' if 'on the map' in chosen else 'from the destination list' if 'destination list' in chosen else 'by a typed sentence',
                                   end=[round(v, 2) for v in end['state']['xy']], speed=end['state']['speed'], from_arrival_point_m=None if gap is None else round(gap, 2),
                                   on_the_lane=lane.polygon.buffer(.05).covers(Point(end['state']['xy'])))
        if not arrival or gap > 1.5 or end['state']['speed'] > .05 or not item['destination']['on_the_lane'] or (sent and sent != place['id']):
            findings.append(dict(kind='did not stop at an arrival point of the chosen place', id=stage_id, **item['destination']))
    if end and end['type'] == 'cancelled':
        item['cancelled_at'] = [round(v, 2) for v in end['state']['xy']]; item['speed_when_cancelled'] = round(end['state']['speed'], 2)
        # v53: where the car then stood. "Cancel queue & stop" halts it at once, except in the middle of a lane change:
        # that lane change is finished first (v47), and then the car must stand straight in a lane, not between two.
        later = [x for x in mine if when(x['time']) >= when(end['time']) and x.get('state') and 'heading' in x['state']]
        rest = next((x for x in later if x['state'].get('speed', 1) <= .05), None)
        moved_on = next((x for x in later if x['type'] == 'activated' and x.get('stage_id') != stage_id), None)
        if rest and moved_on and when(rest['time']) > when(moved_on['time']): rest = None     # the next instruction took over before it stood
        if rest:
            key, along = scene.locate(rest['state']); lane = scene.nodes[key].baseline
            p, q = lane.interpolate(max(0., along - .5)), lane.interpolate(min(lane.length, along + .5))
            turned = abs((rest['state']['heading'] - math.atan2(q.y - p.y, q.x - p.x) + math.pi) % (2 * math.pi) - math.pi)
            item.update(stood_at=[round(v, 2) for v in rest['state']['xy']], stood_on=key, stood_since=rest['time'],
                        off_lane_centre_m=round(lane.distance(Point(rest['state']['xy'])), 2), heading_off_lane_deg=round(math.degrees(turned), 1))
        if end.get('finishing_step'):
            item.update(finished_first=end['finishing_step'], stop_at_route_m=round(end['stop_at_m'], 1))
            if not rest and not moved_on: findings.append(dict(kind='no pose at rest after a cancel inside a lane change', id=stage_id))
            elif rest and (item['off_lane_centre_m'] > .3 or item['heading_off_lane_deg'] > 3.):
                findings.append(dict(kind='a cancel inside a lane change left the car between lanes or at an angle', id=stage_id,
                                     off_lane_centre_m=item['off_lane_centre_m'], heading_off_lane_deg=item['heading_off_lane_deg'], lane=key))
    report.append(item)

outcomes = [(x['action'], x['status']) for x in sorted(report, key=lambda x: when(x['finished']) if x['finished'] else when(t1))]
if outcomes != expected: findings.append(dict(kind='outcomes or order differ', seen=outcomes, expected=expected))
timed = [(when(e['time']), e['state']) for e in mine if e.get('state') and 'heading' in e['state']]
biggest = 0.
for (ta, a), (tb, b) in zip(timed, timed[1:]):
    step, dt = math.dist(a['xy'], b['xy']), (tb - ta).total_seconds()
    biggest = max(biggest, step)
    if step > 16. * dt + 2.: findings.append(dict(kind='two consecutive poses too far apart', step_m=round(step, 1), seconds=round(dt, 2), at=str(tb)))
telemetry = [e for e in mine if e['type'] == 'telemetry']
jumps = max((e['position_jumps'] for e in telemetry), default=0)
if jumps: findings.append(dict(kind='the page counted position jumps', count=jumps))
# poses between instructions (the car following the road, or standing where it arrived): mapped lanes only
for e in mine:
    if e.get('state') and 'heading' in e['state'] and e.get('stage_id') not in ids:
        poses_checked += 1
        if not normal.covers(body(e['state']['xy'], e['state']['heading'])):
            findings.append(dict(kind='body outside mapped space', id=None, what=e['type'], xy=e['state']['xy']))
# The page sends telemetry every 5 s while the car has a route and is not held (app.js). "Cancel queue & stop" holds the car until the
# next instruction, so a gap with a cancel inside it is expected. Any other gap is the browser throttling a page nobody can see.
stops = [when(e['time']) for e in mine if e['type'] == 'cancelled']
suspensions = [dict(after=a['time'], until=b['time'], seconds=round((when(b['time']) - when(a['time'])).total_seconds(), 1), instruction=b.get('stage_id'),
                    car_moved_m=round(math.dist(a['state']['xy'], b['state']['xy']), 1))
               for a, b in zip(telemetry, telemetry[1:])
               if (when(b['time']) - when(a['time'])).total_seconds() > 8. and not any(when(a['time']) < t <= when(b['time']) for t in stops)]
parses = [dict(instruction=e['instruction'], model=e['model'], status=e['result'].get('status'), parser_seconds=(e['result'].get('model_info') or {}).get('parser_seconds'))
          for e in window if e['type'] == 'parse']
result = dict(counted_as_delivery_check=counted, passed=counted and not findings and not suspensions, note=note, trace=str(trace),
              checks_passed=not findings, continuous=not suspensions, suspensions=suspensions,
              suspended_seconds=round(sum(x['seconds'] for x in suspensions), 1), session=session, release='v53', scene=1, mode='safe',
              start=(loaded[-1].get('test_start') if loaded else None), first_event=mine[0]['time'], last_event=mine[-1]['time'],
              seconds=round((when(mine[-1]['time']) - when(mine[0]['time'])).total_seconds(), 1),
              target_speed_kmh=round(mine[0]['state']['target_speed_mps'] * 3.6, 1),
              # a "queued" event names, under "action", the instruction that was running at that moment: what was added is in its stages
              actions_issued=[dict(time=e['time'], what=e['type'],
                                   action=', '.join(s['action'] for s in e.get('stages') or []) if e['type'] == 'queued' else e.get('action'),
                                   label='; '.join(s.get('source_clause') or '' for s in e.get('stages') or []) if e['type'] == 'queued' else None)
                              for e in mine if e['type'] in ('queued', 'cancelled')],
              language=parses, instructions=report, outcomes_in_order=outcomes, poses_checked=poses_checked, poses_compared_with_a_route=compared,
              max_off_route_m=round(worst_off, 3),
              footprint_violations=sum(f['kind'] == 'body outside mapped space' for f in findings), biggest_step_between_poses_m=round(biggest, 1),
              telemetry_events=len(telemetry), position_jumps=jumps, longest_stall_s=max((e['longest_stall'] for e in telemetry), default=0),
              layout_shifts=max((e['layout_shifts'] for e in telemetry), default=0), distance_m=round(max((e['distance_m'] for e in telemetry), default=0), 1),
              moving_seconds=round(max((e['moving_seconds'] for e in telemetry), default=0), 1), findings=findings)
Path(out).write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding='utf-8')
print(json.dumps({k: result[k] for k in ('counted_as_delivery_check', 'passed', 'checks_passed', 'continuous', 'suspended_seconds', 'outcomes_in_order',
                                         'poses_checked', 'poses_compared_with_a_route', 'max_off_route_m', 'footprint_violations', 'position_jumps',
                                         'seconds', 'findings')}, ensure_ascii=True))
sys.exit(0 if not findings and (not counted or not suspensions) else 1)

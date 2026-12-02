"""v53: backing out of a dead end, the mapped side entries, and the key places printed on the map.

The dead end is the one the user's car stood in on 2026-11-28 (a recorded session of the v52 demo):
lane L67839, 22 m long, entered by a right turn or a left turn through an intersection, no exit. Before v53 a
reverse there stopped at the intersection and the next one was refused: the car could not leave.

Every check here looks at the route itself (points, segments, body outline against the map's intersections and
crosswalks), not at what the planner says about it.
    python tests/backout_unit.py        -> tests/results/backout-unit.json
"""
import collections, json, math, pickle, sys, time
from pathlib import Path
root = Path(__file__).parents[1]; sys.path.insert(0, str(root))
import numpy as np
from shapely.geometry import Point
from shapely.prepared import prep
from engine.topology import RoadTopology
from engine.geometry import tangent, footprint, arc
from engine.safety import validate_route
from engine import places
import engine.scene as sc, engine.planner as pl, engine.reversing as rv, engine.safe_task as T
from engine.test_starts import start as test_start

s = pickle.loads((root / 'tests/results' / 'scene1-safe.pkl').read_bytes())
s.topology = RoadTopology(s.graph); s.forward = s.topology.forward
sc.get_scene = pl.get_scene = lambda a, b='safe': s
g, t = s.graph, s.topology
areas = [('intersection', x) for x in g.junction_shapes] + [('crosswalk', x) for x in getattr(g, 'crosswalk_shapes', [])]
surface = prep(g.original_surface)
SPEED = 5.555555555555555
checks = []

def check(name, passed, **more):
    checks.append(dict(name=name, passed=bool(passed), **more))

def body_at(route, d):
    """The car's outline where it has reversed d metres along the route (it faces against its motion)."""
    p = np.asarray(route['points'], float); a = arc(p)
    at = lambda x: np.array([np.interp(min(max(x, 0.), a[-1]), a, p[:, i]) for i in (0, 1)])
    back, front = at(d + .5), at(d - .5)
    return at(d), float(math.atan2(front[1] - back[1], front[0] - back[0]))

def touching(xy, heading, margin=0.):
    body = footprint(xy, heading, 4.8, 2.0, margin)
    return [kind for kind, shape in areas if shape.intersects(body)]

def real_intersection(connector):
    """The map's own record: the id of the intersection a connector belongs to, if it is one (nuPlan types 0, 1, 2)."""
    fid = g.connector_junction.get(connector)
    return fid if g.junction_info.get(fid, {}).get('type') in (0, 1, 2) else None

def raw_no_return():
    """The test's own reckoning, from the raw map graph and not from the planner: the lanes and connectors from which
    driving on never gets back to the road network (the largest set of lanes that can all be driven to from one
    another). Connections: what a lane runs on into, and the lanes beside it; no U-turn that safe mode forbids."""
    ok = lambda k: k in s.nodes and k not in g.disallowed_uturns and (k in g.native_ids or k in g.safe_uturns)
    out = {k: [o for o, r in g.edges.get(k, {}).items() if r in ('forward', 'left', 'right') and ok(o)] for k in s.nodes if ok(k)}
    back = collections.defaultdict(list)
    for a, bs in out.items():
        for b in bs: back[b].append(a)
    order, seen = [], set()
    for first in out:
        if first in seen: continue
        seen.add(first); stack = [(first, iter(out[first]))]
        while stack:
            k, rest = stack[-1]
            for o in rest:
                if o not in seen:
                    seen.add(o); stack.append((o, iter(out[o]))); break
            else:
                order.append(k); stack.pop()
    network, placed = [], set()
    for first in reversed(order):
        if first in placed: continue
        placed.add(first); members, stack = [], [first]
        while stack:
            k = stack.pop(); members.append(k)
            for o in back[k]:
                if o not in placed:
                    placed.add(o); stack.append(o)
        if len(members) > len(network): network = members
    leads, stack = set(network), list(network)
    while stack:
        for o in back[stack.pop()]:
            if o not in leads:
                leads.add(o); stack.append(o)
    return set(out) - leads, set(network)

nowhere, network = raw_no_return()

def audit_way(route, state):
    """What must hold for any way out of a dead end, checked on the route alone."""
    p = np.asarray(route['points'], float); a = arc(p)
    nodes = [m['node_id'] for m in route['segments']]
    kinds = [s.nodes[k].kind for k in nodes]
    problems = []
    if math.dist(p[0], state['xy']) > .05: problems.append('does not start at the car')
    if not route.get('reverse') or route.get('retrace_history'): problems.append('not a declared reverse')
    if any(k not in g.native_ids for k in nodes): problems.append('uses a connection the map does not have')
    if kinds[-1] != 'lane' or 'connector' not in kinds:
        return problems + ['does not cross to a lane']
    if any(g.edges.get(b, {}).get(a_) != 'forward' for a_, b in zip(nodes, nodes[1:])): problems.append('backs along something that is no mapped connection')
    if nodes[0] not in nowhere: problems.append('starts where the road network can still be reached by driving on')
    if nodes[-1] in nowhere: problems.append('stops on a lane that leads nowhere')
    # Between two connectors the car may only pass a lane that leads nowhere itself, or one too short to stand on
    # clear of both intersections.
    first, last = kinds.index('connector'), len(kinds) - 1 - kinds[::-1].index('connector')
    between = [(k, s.nodes[k].baseline.length) for k, kind in list(zip(nodes, kinds))[first:last] if kind == 'lane']
    passed = [k for k, length in between if length >= 8. and k not in nowhere]
    if passed: problems.append(f'passes {passed[0]} without stopping on it')
    declared = [(x['lane'], x['why']) for x in route['back_out'].get('lanes_between', [])]
    if declared != [(k, 'leads_nowhere' if k in nowhere else 'too_short') for k, _ in between]: problems.append('the lanes it declares between the intersections are not the ones it passes')
    counted = len({real_intersection(k) for k, kind in zip(nodes, kinds) if kind != 'lane'} - {None})
    if route['back_out'].get('intersections') != counted: problems.append('the declared number of intersections is not what the map says')
    steps = route.get('task_steps') or []
    if (not steps or any(abs(x['end'] - y['start']) > .01 for x, y in zip(steps, steps[1:])) or steps[0]['start'] > .51
            or abs(steps[-1]['end'] - route['length']) > .01): problems.append('its steps do not cover the whole reverse')
    if abs(a[-1] - route['length']) > .05 or route['length'] > rv.BACK_OUT_MAX_M: problems.append('length')
    for d in np.arange(0., a[-1] + 1e-6, .5):                   # the whole body on mapped road, every half metre
        xy, h = body_at(route, float(d))
        if not surface.covers(footprint(xy, h, 4.8, 2.0)):
            problems.append(f'body off the mapped road at {d:.1f} m'); break
    xy, h = body_at(route, float(a[-1]))
    if touching(xy, h, .3): problems.append('stops touching ' + touching(xy, h, .3)[0])
    if abs(math.remainder(body_at(route, 0.)[1] - state['heading'], math.tau)) > .36: problems.append('the car would have to turn round first')
    return problems

def at(key, offset):
    lane = s.nodes[key]; q = lane.baseline.interpolate(float(offset))
    return dict(xy=[q.x, q.y], heading=tangent(lane.baseline, (q.x, q.y)), node_id=key, speed=0, target_speed_mps=SPEED)

def plan(state, action, **stage):
    return pl.plan(dict(scene=1, mode='safe', state=dict(state), stage={**pl.stage(action), **stage}, remaining=20, elapsed=0))

stuck = dict(xy=[-111.93281565963704, -18.86785638405843], heading=4.668345471599139, node_id='L67839', speed=0, target_speed_mps=SPEED)
arrived = dict(test_start(s, 'dead-end'), target_speed_mps=SPEED)
default = dict(test_start(s, 'default'), target_speed_mps=SPEED)
strip = dict(test_start(s, 'strip'), target_speed_mps=SPEED)

# ---- 1. where nothing can be reached by driving forward
check('no way forward: in the dead-end lane, at the stuck pose and at the arrival point',
      rv.no_way_forward(s, stuck) and rv.no_way_forward(s, arrived))
check('a way forward exists: the default start and the multi-light road are no dead ends',
      not rv.no_way_forward(s, default) and not rv.no_way_forward(s, strip))
# A six-lane road that the map cuts off 96 m after the next light. Its middle lanes only run straight on into
# that stub, but a car on them can change lanes and turn at the light: not a dead end. Beyond the light it is one.
before, beyond = at('L63251', 6.), at('L67412', 50.)
run = [k for k, _, _ in t.corridor('L63251', 6., limit=401)]
check('a lane whose own run ends is no dead end while a lane beside it can still turn (the road cut off after the light)',
      run[-1] == 'L67412' and not t.by_lane.get('L67412') and not t.forward.get('L67412')
      and not rv.no_way_forward(s, before) and not rv.no_way_forward(s, at('L63155', 6.)), own_run=run)
lanes = rv.dead_end(s, beyond)
check('past that light every lane of the road ends: a dead end, and all its lanes are known as one',
      lanes is not None and {'L67412', 'L67295', 'L67532'} <= lanes and all(not t.by_lane.get(k) and not t.forward.get(k) for k in lanes),
      lanes=sorted(lanes or []))
# The planner's lanes that lead nowhere against the test's own reckoning from the raw map graph.
lane_set = lambda keys: {k for k in keys if s.nodes[k].kind == 'lane'}
engine = lane_set(rv.no_return(s))
check('the lanes from which driving on never gets back to the road network: the planner and the raw map graph name the same ones',
      engine == lane_set(nowhere) and 250 < len(engine) < 400 and len(lane_set(network)) > 1200,
      lead_nowhere=len(engine), km=round(sum(s.nodes[k].baseline.length for k in engine) / 1000, 1),
      road_network=len(lane_set(network)), all_lanes=len(lane_set(s.nodes)), differ=sorted(engine ^ lane_set(nowhere))[:10])
# A forecourt: three lanes turn in from the boulevard and fan out into five kerb lanes that all end. The lane the
# car turned in on has a way on (its kerb lane), which leads nowhere: the dead end is two intersections deep.
bellagio = at('L67241', 11.2)
deep = rv.dead_end(s, bellagio)
check('a forecourt is a dead end from its first lane on: the entry lane L67208 leads only to kerb lanes that end',
      deep is not None and 'L67208' in rv.no_return(s) and rv.no_way_forward(s, at('L67208', 20.)) and 'L63198' not in rv.no_return(s)
      and not rv.no_way_forward(s, at('L63198', 60.)), ahead_of_the_kerb_lane=sorted(deep or []))
# The Palazzo kerb lane runs on through two road joins into stubs; one of the lanes beside forks, and both prongs end.
check('a fork whose prongs all end is no way on (The Palazzo kerb lane)', rv.no_way_forward(s, at('L67534', 8.))
      and len([m for m in t.by_lane.get('L67376', []) if m.action == 'go_straight']) == 2)

# ---- 2. the ways out of the user's dead end
ways = [validate_route(s, way, 'reverse', way['length']) for way in rv.back_out(s, dict(stuck), room=(0., 15., 30.))]
info = [w['back_out'] for w in ways]
check('the first way out is along the right-turn entry, the shortest stop first',
      info and info[0]['entry'] == 'C68753' and info[0]['onto_lane'] == 'L67823' and info[0]['room_m'] == 0 and 28 < info[0]['length_m'] < 34
      and info[0]['intersections'] == 1, ways=[(i['entry'], i['entry_kind'], i['length_m'], i['room_m']) for i in info])
check('the left-turn entry is a way out too, after the right-turn entry',
      [i['entry_kind'] for i in info if i['room_m'] == 0] == ['right-turn', 'left-turn'])
problems = {w['back_out']['entry'] + '+' + str(w['back_out']['room_m']): audit_way(w, stuck) for w in ways}
check('every way out: native lanes and connectors only, body on mapped road all the way, stops clear of intersection and crosswalk',
      ways and not any(problems.values()), problems={k: v for k, v in problems.items() if v})
steps = ways[0]['task_steps']
check('the way out is shown as steps: to the intersection, across it, clear of it',
      [x['action'] for x in steps] == ['reverse'] * 3 and steps[1].get('connector') == 'C68753'
      and abs(steps[0]['end'] - steps[1]['start']) < .01 and abs(steps[-1]['end'] - ways[0]['length']) < .01, labels=[x['label'] for x in steps])

# ---- 3. the planner, at the stuck pose
r = plan(stuck, 'reverse')
check('Reverse where the lane behind ends at the intersection: backs out, and says so',
      r['status'] == 'ready' and r.get('route_source') == 'dead_end_back_out' and r['route']['back_out']['entry'] == 'C68753'
      and not audit_way(r['route'], stuck) and 'Dead end' in r['reason'] and 'across the intersection' in r['reason']
      and r['speed_limit_mps'] == 1.5, reason=r.get('reason'))
r = plan(arrived, 'reverse')
check('Reverse with 10 m of lane behind: the ordinary reverse, as before',
      r['status'] == 'ready' and r['route'].get('geometry_source') == 'current_lane_reverse' and abs(r['route']['length'] - 10) < .01
      and 'back_out' not in r and rv.check_reverse_area(s, r['route']) is None, reason=r.get('reason'))
for action, entry in (('go_straight', 'C68753'), ('turn_left', 'C68753'), ('u_turn', 'C68753'), ('turn_right', 'C64483')):
    r = plan(stuck, action)
    phases = r.get('phases') or []
    ok = (r['status'] == 'ready' and len(phases) == 2 and phases[0]['route']['back_out']['entry'] == entry
          and not audit_way(phases[0]['route'], stuck) and phases[0]['stop_at_end'] and phases[0]['speed_limit_mps'] == 1.5
          and not phases[1]['route'].get('reverse'))
    # the forward part starts where the reverse ended, and never drives back into the dead end
    ok = ok and math.dist(phases[0]['route']['points'][-1], phases[1]['route']['points'][0]) < .05
    back_in = [x['node_id'] for x in phases[1]['route']['segments'] if x['node_id'] == 'L67839'] if ok else None
    check(f'{action} in the dead end: back out along {entry}, then the checked forward route, which does not come back in',
          ok and not back_in, status=r['status'], reason=(r.get('reason') or '')[:160])
r = plan(stuck, 'lane_change_left')
check('a lane change in the dead end does not back out by itself: it waits',
      r['status'] == 'waiting' and not r.get('reverse_assist') and not r.get('phases'), status=r['status'])
mgm = next(p for p in places.labels(s) if p['name'] == 'MGM Grand')
r = plan(arrived, 'navigate_to', place_text=mgm['full'], place_role='destination', place_id=mgm['id'], source_clause=f"Take me to {mgm['full']}.")
phases = r.get('phases') or []
check('a trip to another place from the dead end: back out, then the route to the place',
      r['status'] == 'ready' and len(phases) == 2 and phases[0]['route'].get('back_out') and not audit_way(phases[0]['route'], arrived)
      and r.get('destination', {}).get('id') == mgm['id'], reason=(r.get('reason') or '')[:160])

# ---- 3b. a dead end two intersections deep, and a lane whose only mapped way in is a side entry
def trip(state, name):
    place = next(p for p in places.labels(s) if p['name'] == name)
    return plan(state, 'navigate_to', place_text=place['full'], place_role='destination', place_id=place['id'], source_clause=f"Take me to {place['full']}.")

r = trip(bellagio, 'Caesars Palace')
phases = r.get('phases') or []
out = (phases[0]['route'] if phases else {}).get('back_out') or {}
check('from the Bellagio kerb lane: back out across both intersections onto the boulevard, passing the forecourt entry lane, then drive on',
      r['status'] == 'ready' and len(phases) == 2 and out.get('onto_lane') == 'L63198' and out.get('intersections') == 2
      and out.get('lanes_between') == [dict(lane='L67208', length_m=out['lanes_between'][0]['length_m'], why='leads_nowhere')]
      and not audit_way(phases[0]['route'], bellagio) and 'across 2 intersections' in r['reason'] and 'The lane on the way only leads into this dead end.' in r['reason']
      and not {x['node_id'] for x in phases[1]['route']['segments']} & ({'L67208', 'L67480', 'L67321'} | (deep or set())),
      back_out_m=out.get('length_m'), room_m=out.get('room_m'), then_m=round(phases[1]['route']['length']) if phases else None,
      reason=(r.get('reason') or '')[:260], steps=[x['label'] for x in (phases[0]['route'].get('task_steps') if phases else [])])
# 6 m into the kerb lane, the body clear of the intersection behind: an ordinary reverse has under 4 m.
back = at('L67241', 6.)
r = plan(back, 'reverse')
check('Reverse near the back of that kerb lane: the same way out, as one reverse, and it says why it goes that far',
      not touching(back['xy'], back['heading']) and r['status'] == 'ready' and r.get('route_source') == 'dead_end_back_out'
      and r['route']['back_out']['intersections'] == 2 and r['route']['back_out']['onto_lane'] == 'L63198' and not audit_way(r['route'], back)
      and 'along the mapped way in, across 2 intersections' in r['reason'] and 'The lane on the way only leads into this dead end.' in r['reason'],
      length=round(r['route']['length'], 1) if r.get('route') else None, reason=r.get('reason'))
# The Palazzo's kerb lane begins at a road join: its only mapped way in is the side connector out of a 3.7 m lane
# that leads nowhere else, and that lane is entered by a right turn at a light.
kerb = at('L67534', 8.)
ways_out = [validate_route(s, way, 'reverse', way['length']) for way in rv.back_out(s, dict(kerb))]
first = ways_out[0]['back_out'] if ways_out else {}
check('The Palazzo kerb lane has no mapped way in but its side entry: the back-out is along that connector, declared as the way in',
      first.get('entry') == 'C69558' and first.get('entry_kind') == 'side' and first.get('connectors') == ['C69558', 'C69847']
      and first.get('onto_lane') == 'L64381' and first.get('intersections') == 1 and [x['lane'] for x in first.get('lanes_between', [])] == ['L67512']
      and not audit_way(ways_out[0], kerb)
      and [x['label'] for x in ways_out[0]['task_steps']] == [
          'Reverse along this dead-end lane to the road join behind it', 'Back through the road join along the mapped side connector',
          'Keep reversing along the next lane: it only leads into this dead end',
          'Back out across the intersection along the mapped right-turn entry', 'Reverse clear of the intersection and stop'],
      ways=[(w['back_out']['entry'], w['back_out']['onto_lane'], w['back_out']['length_m']) for w in ways_out],
      steps=[x['label'] for x in ways_out[0]['task_steps']] if ways_out else None)
r = trip(kerb, 'Treasure Island')
phases = r.get('phases') or []
check('from The Palazzo kerb lane to another place: back out along the side entry, then the route',
      r['status'] == 'ready' and len(phases) == 2 and (phases[0]['route'].get('back_out') or {}).get('entry') == 'C69558'
      and not audit_way(phases[0]['route'], kerb), status=r['status'], reason=(r.get('reason') or '')[:220])

# ---- 4. away from a dead end nothing changes: no reverse newly enters an intersection
# Sixty lanes that begin at an intersection and lead somewhere, the car 6 m into each, clear of the intersection:
# "Reverse 10 m" there must stop short or wait, exactly as before v53, and never be a back-out.
scanned, shortened, waited, wrong = 0, 0, 0, {}
for k in sorted(s.nodes):
    n = s.nodes[k]
    if n.kind != 'lane' or n.baseline.length < 20 or not (t.by_lane.get(k) or t.forward.get(k)) or k in nowhere:
        continue
    first = Point(n.baseline.coords[0])
    if not any(shape.distance(first) < 1. for shape in g.junction_shapes):
        continue
    state = at(k, 6.)
    if not surface.covers(footprint(state['xy'], state['heading'], 4.8, 2.0)) or touching(state['xy'], state['heading']):
        continue
    scanned += 1
    r = plan(state, 'reverse')
    route = r.get('route')
    trouble = []
    if rv.no_way_forward(s, state): trouble.append('seen as a dead end')
    if r.get('route_source') == 'dead_end_back_out' or r.get('back_out') or (route or {}).get('back_out'): trouble.append('backs out')
    if r['status'] == 'waiting':
        waited += 1
    elif r['status'] != 'ready' or not route:
        trouble.append('status ' + r['status'])
    else:
        shortened += bool(route.get('reverse_limited'))
        a = arc(np.asarray(route['points'], float))[-1]
        if a > 10.02: trouble.append('longer than asked')
        for d in np.arange(0., a + 1e-6, .5):
            xy, hh = body_at(route, float(d))
            if touching(xy, hh, -.05):          # the body, less 5 cm: the planner stops where the outline is just clear
                trouble.append(f'body in {touching(xy, hh, -.05)[0]} after {d:.1f} m'); break
    if trouble: wrong[k] = trouble
    if scanned >= 60: break
check('with a way forward, "Reverse 10 m" beside an intersection stops short of it or waits, and never backs out (60 lanes)',
      scanned == 60 and shortened + waited >= 50 and not wrong, lanes=scanned, stopped_short=shortened, waited=waited, wrong=wrong)
r = plan(before, 'reverse')
check('on the cut-off road before its last light, Reverse stops short of the intersection behind, as before v53',
      r['status'] == 'ready' and r['route'].get('reverse_limited') and r['route']['length'] < 5 and r.get('route_source') != 'dead_end_back_out',
      status=r['status'], length=(r.get('route') or {}).get('length'), reason=(r.get('reason') or '')[:120])
r = plan(strip, 'go_straight')
check('with a way forward, no automatic reverse at all', r['status'] == 'ready' and not r.get('reverse_assist') and not r.get('phases'))

# ---- 5. every lane of the map that ends, and every lane that leads nowhere
ends = [k for k, n in s.nodes.items() if n.kind == 'lane' and not t.by_lane.get(k) and not t.forward.get(k)]

def last_pose(k):
    """The pose a forward route into lane k stops at: the last point where the whole body is on mapped road."""
    for key, begin, end in t.reverse_corridor(k, s.nodes[k].baseline.length, limit=40.):
        line = s.nodes[key].baseline
        for off in np.arange(begin, end - 1e-6, -.5):
            q = line.interpolate(float(off)); h = tangent(line, (q.x, q.y))
            if surface.covers(footprint((q.x, q.y), h, 4.8, 2.0)):
                return dict(xy=[q.x, q.y], heading=h, node_id=key, speed=0, target_speed_mps=SPEED)
    return None

def middle_pose(k):
    """A pose half way along lane k, if the whole body is on mapped road there."""
    line = s.nodes[k].baseline; q = line.interpolate(line.length / 2); h = tangent(line, (q.x, q.y))
    return dict(xy=[q.x, q.y], heading=h, node_id=k, speed=0, target_speed_mps=SPEED) if surface.covers(footprint((q.x, q.y), h, 4.8, 2.0)) else None

started, beside, beside_backs_out = time.perf_counter(), [], []
for k in sorted(ends):
    state = last_pose(k)
    if state is not None and k not in nowhere:
        # The lane ends, a lane beside it goes on: a lane change is the way, and a reverse stays the ordinary one.
        beside.append(k)
        r = plan(state, 'reverse')
        if rv.no_way_forward(s, state) or r.get('route_source') == 'dead_end_back_out' or (r.get('route') or {}).get('back_out'): beside_backs_out.append(k)
check('a lane that ends beside a lane that goes on is no dead end: its reverse is the ordinary one',
      beside and not beside_backs_out and all(k not in rv.no_return(s) for k in beside), lanes_that_end=len(ends), beside_a_lane_that_goes_on=beside,
      but_backs_out=beside_backs_out)

# Every lane that leads nowhere, the car standing in it (at its end where it ends, half way along it otherwise).
standing, far, dead, bad, none, lengths, rooms = 0, [], 0, {}, [], [], []
crossed, kinds_used, passed = collections.Counter(), collections.Counter(), collections.Counter()
for k in sorted(lane_set(nowhere)):
    state = last_pose(k) if k in ends else middle_pose(k)
    if state is None:
        continue                 # a stub shorter than the car, or a lane narrower than the car where it was tried
    standing += 1
    if not rv.no_way_forward(s, state):
        far.append(k); continue  # what can still be driven to goes on for more than 400 m: not called a dead end
    dead += 1
    found = None
    for way in rv.back_out(s, state):
        try:
            found = validate_route(s, way, 'reverse', way['length'])
            break
        except ValueError:
            continue
    if not found:
        none.append(k); continue
    lengths.append(found['length'])
    crossed[found['back_out']['intersections']] += 1
    kinds_used[found['back_out']['entry_kind']] += 1
    for lane in found['back_out']['lanes_between']: passed[lane['why']] += 1
    trouble = audit_way(found, state)
    if trouble: bad[k] = trouble
lengths.sort()
check('every dead end of the map a car can stand in: nine in ten have a checked way out to the road network, and every way passes the audit',
      dead >= 200 and len(lengths) >= .9 * dead and not bad,
      lanes_that_lead_nowhere=len(lane_set(nowhere)), a_car_can_stand_in=standing, goes_on_for_more_than_400_m=far, dead_ends=dead,
      with_a_way_out=len(lengths), without=none, failing_the_audit=bad,
      way_out_m=dict(shortest=round(lengths[0], 1), median=round(lengths[len(lengths) // 2], 1), longest=round(lengths[-1], 1)),
      intersections_crossed={str(n): c for n, c in sorted(crossed.items())}, entry=dict(kinds_used), lanes_passed=dict(passed),
      seconds=round(time.perf_counter() - started, 1))

# ---- 6. mapped side entries: a connector that runs straight on into the lane beside, only for trips to a place
moves = [m for ms in t.side_entries.values() for m in ms]
recorded = {m.target for ms in t.by_lane.values() for m in ms}
check('side entries are native connectors into lanes with no other mapped way in, and no lane query follows one',
      len(moves) > 100 and all(m.connector in g.native_ids and m.connector not in t.by_connector and m.target not in recorded
                               and m.connector not in t.forward.get(m.source, []) and abs(m.lateral) > 2.2 for m in moves),
      side_entries=len(moves))
check('The Palazzo kerb lane is entered through one', any(m.connector == 'C69558' for m in T._branch_edges(s, 'L67512'))
      and not any(m.connector == 'C69558' for m in t.by_lane.get('L67512', [])))
palazzo = next(p for p in places.labels(s) if p['name'] == 'The Palazzo')
r = plan(strip, 'navigate_to', place_text=palazzo['full'], place_role='destination', place_id=palazzo['id'], source_clause='Take me to The Palazzo.')
route = r.get('route') or {}
kept = [x for x in route.get('task_steps', []) if x.get('side')]
check('a trip to The Palazzo (no route before v53) ends on its kerb lane, through the mapped side entry, as a declared step',
      r['status'] == 'ready' and route['segments'][-1]['node_id'] == 'L67534' and any(x.get('branch') == 'C69558' and x['side'] == 'right' for x in kept)
      and route.get('safety', {}).get('footprint_checked'), reason=(r.get('reason') or '')[:160], length=round(route.get('length', 0)))
r = plan(strip, 'go_straight')
check('going straight never takes a side entry', r['status'] == 'ready'
      and not [x['node_id'] for x in r['route']['segments'] if any(x['node_id'] == m.connector for m in moves)])

# ---- 7. the key places printed on the map
keys = places.labels(s)
by_id = places.index()['by_id']
check('about fifty key places, each one an entry of the places file with an arrival lane, largest first',
      45 <= len(keys) <= 55 and len({p['id'] for p in keys}) == len(keys) and len({p['name'] for p in keys}) == len(keys)
      and all(p['id'] in by_id and any(a['lane'] in s.nodes for a in by_id[p['id']]['arrivals']) and p['full'] == by_id[p['id']]['name'] for p in keys)
      and all(a['area'] >= b['area'] for a, b in zip(keys, keys[1:])) and all(p['kind'] in places.KEY_KINDS for p in keys),
      places=len(keys), kinds={k: sum(p['kind'] == k for p in keys) for k in sorted({p['kind'] for p in keys})})
check('the famous ones are among them', {'Bellagio', 'Caesars Palace', 'MGM Grand', 'Luxor', 'The Venetian', 'The Palazzo', 'Treasure Island',
                                         'Welcome to Fabulous Las Vegas Sign'} <= {p['name'] for p in keys})
check('the test start "Dead end" is the arrival point in that lane', arrived['node_id'] == 'L67839' and arrived['test_start'] == 'dead-end'
      and math.dist(arrived['xy'], stuck['xy']) < 12)

(root / 'tests/results' / 'backout-unit.json').write_text(json.dumps(checks, indent=1, default=str))
print(json.dumps([dict(name=c['name'], passed=c['passed']) for c in checks], indent=1))
failed = [c for c in checks if not c['passed']]
if failed:
    print(json.dumps(failed, indent=1, default=str))
assert not failed

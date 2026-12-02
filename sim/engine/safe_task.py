import os
"""Search a complete mapped task for one junction maneuver, including lane preparation.

Search states are real lane positions. Edges are neutral mapped travel or one
checked adjacent change toward the requested maneuver. A goal is a native exit of
the requested kind, or a permitted innermost junction U-turn. The whole route
must pass before any preparation is installed on the vehicle. This only runs when
the current lane has no direct exit, so a direct maneuver never gains a lane change.
"""
import heapq
from .merge import straight_merge
from .junction_index import junction_of
import itertools
import time
import numpy as np
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree
from .geometry import arc, tangent, angle_diff
from .routes import assemble, assemble_tail
from .lane_changes import transition
from .intent import validate_intent
from .safety import validate_route, innermost


# Which way a preparation may move for each maneuver. A straight exit can lie on
# either side of a turn-only lane; a turn is only prepared toward its own side. A
# U-turn may first leave a turn-only inner lane to the right, travel on, and then
# return left to the innermost lane of a junction that permits it.
SIDES = {'u_turn':('lane_change_left','lane_change_right'), 'turn_left':('lane_change_left',),
         'turn_right':('lane_change_right',),
         'go_straight':('lane_change_left','lane_change_right')}
DELTA = {'lane_change_left':-1, 'lane_change_right':1}
# Only a U-turn may use one declared turn, when its road has no permitted U-turn at
# all. The cost makes any sequence without that turn win if it exists in range.
TURN_COST = 400.
# A detour (second pass, only after the direct search failed) may take up to five
# native junction turns anywhere, e.g. around a block, to reach the road the
# instruction is about. Each turn costs as much as 400 m, so fewer turns win.
DETOUR_TURNS = 5
# v50: a route to a named place is a detour search whose goal is a lane position; it may take more turns.
DESTINATION_TURNS = 8
# v53: a route to a place. The wide search of v50 gets DESTINATION_WIDE_SECONDS; when it runs out of time, the
# narrow search (plan_task, guide['strict']) follows the cheapest lane-graph way within STRICT_SLACK metres, for
# at most STRICT_ROUNDS rounds and STRICT_SECONDS, and its route may be DESTINATION_REACH_M long (the wide search:
# 4 km, which left the far end of the Strip out of reach from the other end).
DESTINATION_WIDE_SECONDS = 2.5
DESTINATION_REACH_M = 9000.
STRICT_ROUNDS = 40
STRICT_SECONDS = 5.
STRICT_SLACK = 10.
MERGE_COST = 30.
DETOUR_SLACK = float(os.environ.get('DETOUR_SLACK', 150.))
DETOUR_LABEL = {'u_turn':'Turn onto the original road, heading the opposite way',
                'go_straight':'Turn back onto the road straight ahead',
                'turn_left':'Turn onto the road the left turn leads to',
                'turn_right':'Turn onto the road the right turn leads to'}
FINAL_LABEL = {'u_turn':'U-turn from the innermost lane at the intersection',
               'turn_left':'Turn left at the mapped junction exit',
               'turn_right':'Turn right at the mapped junction exit',
               'go_straight':'Go straight through the mapped junction exit'}


def _crosses_junction(scene, curve):
    """Task preparation happens on the road between junctions, not inside one."""
    shapes = scene.graph.junction_shapes
    if not shapes:
        return False
    tree = scene.__dict__.get('junction_tree')
    if tree is None:
        tree = scene.__dict__['junction_tree'] = STRtree(shapes)
    return len(tree.query(LineString(curve),predicate='intersects')) > 0


# v53: how many checked lane changes are kept from one search to the next. Each holds its sampled path (about 0.4 MB),
# nothing ever dropped them, and the planner process, which lives as long as the service, grew by about 47 MB with
# every trip to a place (5 GB after a hundred). One search uses up to about 700; the oldest go first.
TRANSITION_MEMO = 1000


def _transition(scene, xy, lane, offset, target, side, length):
    """Same checked lane change, memoised: many search paths reach one lane position."""
    cache = scene.__dict__.setdefault('task_transitions', {})
    slot = (lane, round(offset, 2), target, side, length, round(float(xy[0]), 2), round(float(xy[1]), 2))
    if slot not in cache:
        if len(cache) >= TRANSITION_MEMO:
            for old in list(cache)[:TRANSITION_MEMO // 3]:
                del cache[old]
        try:
            cache[slot] = transition(scene, dict(xy=xy), lane, offset, target, {'action': side}, length=length)
        except ValueError as error:
            cache[slot] = ValueError(str(error))     # the message only: the caught error would keep its whole call stack alive
    if isinstance(cache[slot], ValueError):
        raise ValueError(str(cache[slot]))
    return cache[slot]


def _goals(scene, key, action):
    """Movements that satisfy the action from this lane under the map policy."""
    node = scene.nodes[key]
    if node.kind != 'lane':
        return []
    if action == 'u_turn':
        if not innermost(node,scene.graph.lane_groups):
            return []
        return [m for m in scene.topology.options(key,'u_turn') if m.connector in scene.graph.safe_uturns]
    # A road bend that happens to curve left is not a junction turn, so it cannot
    # justify lane changes. It stays neutral travel; straight may still end on one.
    return [m for m in scene.topology.options(key,action) if m.connector in scene.graph.native_ids
            and (action == 'go_straight' or not m.road_bend)]


def _approach_movements(scene, key):
    """Native turns from a lane whose road offers no way to continue straight."""
    node = scene.nodes[key]
    if node.kind != 'lane' or scene.topology.forward.get(key):
        return []
    return [m for name in ('turn_left','turn_right') for m in scene.topology.options(key,name)
            if m.connector in scene.graph.native_ids and not m.road_bend]


def _turn_edges(scene, key):
    """Native junction turns available from this lane; a road bend is not a turn."""
    node = scene.nodes[key]
    if node.kind != 'lane':
        return []
    return [m for name in ('turn_left','turn_right') for m in scene.topology.options(key,name)
            if m.connector in scene.graph.native_ids and not m.road_bend]


def _branch_edges(scene, key):
    """v50: the other native ways out of a lane that are not junction turns: a fork, a bend that splits into
    parallel lanes, a second straight exit. The lane corridor follows only its first continuation; a route to
    a place may take any of them."""
    node = scene.nodes[key]
    if node.kind != 'lane':
        return []
    own = scene.topology.forward.get(key, [])[:1]
    found = [m for m in scene.topology.by_lane.get(key, []) if m.connector in scene.graph.native_ids
             and m.connector not in own and m.action != 'u_turn' and (m.action == 'go_straight' or m.road_bend)]
    # v53: ... and the mapped connector into a lane the road gains inside the intersection, where that lane has no
    # other mapped way in (topology.side_entries). The Palazzo's kerb lane is one: before v53 it could be entered
    # only by a lane change, for which its 17 m have no room.
    return found+[m for m in _side_entries(scene, key) if m.connector in scene.graph.native_ids]


def _side_entries(scene, key):
    return getattr(scene.topology, 'side_entries', {}).get(key, [])


def _turn_count(turns):
    """Junction turns in a search state; a branch taken toward a place is not one."""
    return sum(1 for t in turns if not t.get('branch'))


def _detour_edges(scene, key, uturns=True):
    """Detour steps at a lane end: native turns, plus a permitted U-turn spot."""
    edges = _turn_edges(scene, key)
    if uturns:
        edges += _goals(scene, key, 'u_turn')
    return edges


def _detour_targets(scene, located, state, action):
    """Lanes that count as reaching the instruction's road on a detour."""
    key, start = located
    nodes, groups = scene.nodes, scene.graph.lane_groups
    if action == 'u_turn':
        # The original road, opposite direction: opposing lanes to the left of
        # the current road from 300 m behind to 300 m ahead.
        samples = []
        for k, a, b in scene.topology.corridor(key, start, limit=300):
            for s in np.arange(a, b, 15.):
                samples.append((nodes[k].baseline, float(s)))
        for k, a, b in scene.topology.reverse_corridor(key, start, 300):
            for s in np.arange(b, a, 15.):
                samples.append((nodes[k].baseline, float(s)))
        found = set()
        for line, s in samples:
            p = line.interpolate(s); h = tangent(line, p)
            left = np.array([-np.sin(h), np.cos(h)])
            for i in scene.tree.query(p.buffer(30), predicate='intersects'):
                other = nodes[scene.keys[int(i)]]
                if other.kind != 'lane' or other.key in found:
                    continue
                q = other.baseline.interpolate(other.baseline.project(p))
                offset = np.asarray(q.coords[0]) - np.asarray(p.coords[0])
                if (abs(angle_diff(tangent(other.baseline, q), h)) > np.radians(150)
                        and 0 < float(offset @ left) < 30):
                    found.add(other.key)
        return found
    # Straight or a turn: the road the matching exit of the next junction leads to,
    # from any lane of the approach, plus a stretch of that road. A turn means the
    # next junction along this road that has one; straight means the junction
    # where this lane stops going straight.
    def group_exits(entry, kind):
        return {m.target for lane in groups.get(entry.lane_group, [entry])
                for m in scene.topology.options(lane.key, kind)
                if m.connector in scene.graph.native_ids and (kind == 'go_straight' or not m.road_bend)}
    exits, here, offset, travelled, visited = set(), key, start, 0., set()
    while not exits and travelled < 1200:
        last = None
        for k, a, b in scene.topology.corridor(here, offset, limit=1200-travelled):
            last = (k, a, b); travelled += b-a
            node = nodes[k]
            if (action != 'go_straight' and node.kind == 'lane' and b >= node.baseline.length-.05
                    and node.lane_group not in visited):
                visited.add(node.lane_group)
                exits = group_exits(node, action)
                if exits:
                    break
        if exits or last is None or last[2] < nodes[last[0]].baseline.length-.05 or nodes[last[0]].kind != 'lane':
            break
        entry = nodes[last[0]]
        if action == 'go_straight':
            exits = group_exits(entry, action)
            break
        # This lane stops here; the road may still go on from its other lanes.
        onward = sorted(group_exits(entry, 'go_straight'))
        if not onward:
            break
        here, offset = onward[0], 0.
    found = set()
    for t in exits:
        for lane in groups.get(nodes[t].lane_group, [nodes[t]]):
            found.update(k for k, _, _ in scene.topology.corridor(lane.key, 0, limit=200))
    return found


def _detour_reachable(scene, goals):
    incoming = scene.__dict__.get('detour_incoming')
    if incoming is None:
        incoming = {}
        for key in scene.nodes:
            nexts = list(scene.topology.forward.get(key, []))
            for side in ('lane_change_left', 'lane_change_right'):
                nexts += scene.topology.lateral_options(key, {'action': side})
            nexts += [m.target for m in _turn_edges(scene, key)]
            for target in nexts:
                incoming.setdefault(target, []).append(key)
        scene.__dict__['detour_incoming'] = incoming
    reached, stack = set(goals), list(goals)
    while stack:
        for key in incoming.get(stack.pop(), []):
            if key not in reached:
                reached.add(key); stack.append(key)
    return reached


def _lateral_ok(scene, key):
    """A lane change may start here: not on a connector inside an intersection."""
    node = scene.nodes[key]
    return node.kind == 'lane' or not _crosses_junction(scene, np.asarray(node.baseline.coords))


def _detour_costs(scene, goals0, goals1, turn_cost, banned=frozenset(), branches=False):
    """Lower-bound driving cost to a detour goal from the start of each lane.

    Two layers: before the first junction turn (layer 0) and after it (layer 1).
    Lane changes cost 20 m like the search; geometry is not checked here, so the
    numbers only guide the checked search toward roads that can lead home.
    """
    import heapq as _heap
    name = 'destination_incoming_cost' if branches else 'detour_incoming_cost'
    incoming = scene.__dict__.get(name)
    if incoming is None:
        incoming = {}
        for key, node in scene.nodes.items():
            length = float(node.baseline.length)
            # The checked search follows a corridor's first straight continuation.
            for target in scene.topology.forward.get(key, [])[:1]:
                incoming.setdefault(target, []).append((key, length, False, None))
            if _lateral_ok(scene, key):
                for side in ('lane_change_left', 'lane_change_right'):
                    for target in scene.topology.lateral_options(key, {'action': side}):
                        incoming.setdefault(target, []).append((key, 20., False, ('lateral', key, target)))
            for movement in _detour_edges(scene, key):
                extra = length+float(scene.nodes[movement.connector].baseline.length)
                incoming.setdefault(movement.target, []).append((key, extra, True, ('turn', movement.connector)))
            for movement in (_branch_edges(scene, key) if branches else []):
                extra = length+float(scene.nodes[movement.connector].baseline.length)
                incoming.setdefault(movement.target, []).append((key, extra, False, ('turn', movement.connector)))
        scene.__dict__[name] = incoming
    cost = [dict.fromkeys(goals0, 0.), dict.fromkeys(goals1, 0.)]
    heap = [(0., layer, key) for layer in (0, 1) for key in cost[layer]]
    _heap.heapify(heap)
    while heap:
        value, layer, key = _heap.heappop(heap)
        if value > cost[layer].get(key, float('inf')):
            continue
        for source, step, turning, edge in incoming.get(key, []):
            # A turn always lands in layer 1, from either layer.
            if (turning and layer == 0) or edge in banned:
                continue
            total = value+step+(turn_cost if turning else 0.)
            for into in ((0, 1) if turning else (layer,)):
                if total < cost[into].get(source, float('inf')):
                    cost[into][source] = total
                    _heap.heappush(heap, (total, into, source))
    return cost


def _detour_guide(scene, to_go, key, offset, turn_cost, banned, uturns):
    """Follow the cheapest lane-graph way home: the edges the checked search may use."""
    lateral, turns, layer, used = set(), set(), 0, 0
    for _ in range(400):
        here = to_go[layer].get(key)
        if here is None or here <= 1e-6:
            break
        node = scene.nodes[key]
        rest = max(0., float(node.baseline.length)-offset)
        options = [(rest+to_go[layer].get(t, float('inf')), 0, t, layer, None) for t in scene.topology.forward.get(key, [])[:1]]
        if _lateral_ok(scene, key):
            options += [(20.+to_go[layer].get(t, float('inf')), 1, t, layer, ('lateral', key, t))
                        for side in ('lane_change_left', 'lane_change_right')
                        for t in scene.topology.lateral_options(key, {'action': side})
                        if ('lateral', key, t) not in banned]
        for movement in _detour_edges(scene, key, uturns and not used):
            edge = ('turn', movement.connector)
            if edge in banned:
                continue
            options.append((rest+float(scene.nodes[movement.connector].baseline.length)+turn_cost
                +to_go[1].get(movement.target, float('inf')), 2, movement.target, 1, edge))
        if not options:
            break
        value, kind, target, layer, edge = min(options, key=lambda o: o[0])
        if value == float('inf'):
            break
        if kind == 1:
            lateral.add(edge[1:])
        elif kind == 2:
            turns.add(edge[1])
            used += movement_is_uturn(scene, edge[1])
        key, offset = target, (offset if kind == 1 else 0.)
    return dict(lateral=lateral, turns=turns)


def movement_is_uturn(scene, connector):
    return int(connector in scene.graph.safe_uturns)


def lane_exit_actions(scene, state, limit=300.):
    """Turns this lane is committed to when it has no straight exit ahead."""
    located = scene.locate(state)
    if not located:
        return []
    last = None
    for last in scene.topology.corridor(located[0], located[1], limit=limit):
        pass
    if last is None or last[2] < scene.nodes[last[0]].baseline.length-.05:
        return []
    movements = [m for m in scene.topology.by_lane.get(last[0], [])
                 if m.connector in scene.graph.native_ids]
    if any(m.action == 'go_straight' for m in movements):
        return []
    return list(dict.fromkeys(m.action for m in movements if m.action in ('turn_left', 'turn_right')))


def at_dead_end(scene, state, reach=60.):
    """True when the road ahead ends within `reach` metres with no exit of any kind."""
    located = scene.locate(state)
    if not located:
        return False
    last = None
    for key, start, end in scene.topology.corridor(*located, limit=reach + 1):
        last = (key, start, end)
    if last is None:
        return False
    key, _, end = last
    if end < scene.nodes[key].baseline.length - .05:
        return False
    return not scene.topology.by_lane.get(key) and not scene.topology.forward.get(key)


def _reachable(scene, action):
    cache = scene.__dict__.setdefault('task_reachable',{})
    if action in cache:
        return cache[action]
    incoming = {}
    for key in scene.nodes:
        lateral = [t for side in SIDES[action] for t in scene.topology.lateral_options(key,{'action':side})]
        for target in [*scene.topology.forward.get(key,[]),*lateral]:
            incoming.setdefault(target,[]).append(key)
        if action == 'u_turn':
            for turn in _approach_movements(scene,key):
                incoming.setdefault(turn.target,[]).append(key)
    if action == 'u_turn':
        reached = {p['source'] for p in scene.graph.safe_uturns.values()}
    else:
        reached = {key for key in scene.nodes if _goals(scene,key,action)}
    stack = list(reached)
    while stack:
        for key in incoming.get(stack.pop(),[]):
            if key not in reached:reached.add(key);stack.append(key)
    cache[action] = reached
    return reached


def _lead(scene, state, prefix, markers, sections):
    if not sections:
        return dict(points=prefix or [state['xy']], segments=list(markers))
    route = assemble(scene, sections, None if prefix else state, prefix=prefix or None)
    route['segments'] = list(markers) + route['segments']
    return route


def _steps(preparations, begin, finish, entry, rank, destination, action='u_turn', turns=(), detour=False):
    steps, previous = [], 0.
    middle = list(turns[:-1]) if detour else list(turns)
    for prep in sorted([*preparations,*middle],key=lambda x:x['start']):
        if prep['start']-previous > .5:
            steps.append(dict(action='keep_lane',start=previous,end=prep['start'],
                label='Follow mapped lanes to the next step'))
        if prep['action'] == 'u_turn':
            steps.append(dict(action='u_turn',start=prep['start'],end=prep['end'],connector=prep['connector'],
                label='Make a U-turn at the permitted spot (detour)'))
            previous = prep['end']
            continue
        if prep['action'] in ('turn_left','turn_right'):
            side = 'left' if prep['action'] == 'turn_left' else 'right'
            steps.append(dict(action=prep['action'],start=prep['start'],end=prep['end'],connector=prep['connector'],
                label=(f'Turn {side} (detour)' if detour else f'Turn {side} to reach a road with a permitted U-turn')))
            previous = prep['end']
            continue
        side = 'left' if prep['action'] == 'lane_change_left' else 'right'
        steps.append(dict(action=prep['action'],start=prep['start'],end=prep['end'],
            label=f"Change {side}: lane {prep['source_rank']} to lane {prep['target_rank']}"
                  + (' (late merge into the junction)' if prep.get('kind') == 'merge' else ''),
            source=prep['source_corridor'],target=prep['target']))
        previous = prep['end']
    if detour:
        last = turns[-1]
        if last['start']-previous > .5:
            steps.append(dict(action='keep_lane',start=previous,end=last['start'],
                label='Follow mapped lanes to the next step'))
        steps.append(dict(action=action,start=last['start'],end=last['end'],connector=last['connector'],
            label=DETOUR_LABEL[action],target=destination))
        return steps
    if begin-previous > .5:
        steps.append(dict(action='keep_lane',start=previous,end=begin,
            label=(f'Follow mapped lanes to the innermost U-turn entry (lane {rank})' if action == 'u_turn'
                   else f'Follow mapped lanes to the junction entry (lane {rank})'),target=entry))
    steps.append(dict(action=action,start=begin,end=finish,
        label=FINAL_LABEL[action],source=entry,target=destination))
    return steps


def _destination_steps(preparations, turns, finish):
    """Readable steps of a route to a place: lane changes and turns in driving order, then the arrival."""
    steps, previous = [], 0.
    for item in sorted([*preparations, *turns], key=lambda x: x['start']):
        if item['start']-previous > .5:
            steps.append(dict(action='keep_lane',start=previous,end=item['start'],label='Follow mapped lanes to the next step'))
        if item['action'] == 'u_turn':
            steps.append(dict(action='u_turn',start=item['start'],end=item['end'],connector=item['connector'],
                label='Make a U-turn at the permitted spot'))
        elif item.get('side'):
            steps.append(dict(action='keep_lane',start=item['start'],end=item['end'],branch=item['connector'],side=item['side'],
                label=f"Keep {item['side']} through the intersection, along the mapped connector into the lane the road gains there"))
        elif item.get('branch'):
            way = {'turn_left':'left branch','turn_right':'right branch'}.get(item['action'],'branch straight ahead')
            steps.append(dict(action='keep_lane',start=item['start'],end=item['end'],branch=item['connector'],
                label=f'Take the {way} where the lane splits'))
        elif item['action'] in ('turn_left','turn_right'):
            steps.append(dict(action=item['action'],start=item['start'],end=item['end'],connector=item['connector'],
                label='Turn left' if item['action'] == 'turn_left' else 'Turn right'))
        else:
            side = 'left' if item['action'] == 'lane_change_left' else 'right'
            steps.append(dict(action=item['action'],start=item['start'],end=item['end'],
                label=f"Change {side}: lane {item['source_rank']} to lane {item['target_rank']}"
                      + (' (late merge into the junction)' if item.get('kind') == 'merge' else ''),
                source=item.get('source_corridor'),target=item.get('target')))
        previous = item['end']
    if finish-previous > .5:
        steps.append(dict(action='keep_lane',start=previous,end=finish,label='Follow mapped lanes to the arrival point'))
    return steps


def plan_task(scene, state, diagnostics=None, max_distance=1200, max_states=160, action='u_turn', detour=False, guide=None, merges=False,
              junction=None, after_m=None, destination=None):
    """junction: the maneuver must use a connector of this intersection (v48).
    after_m: the maneuver must begin at least this far along the route.
    destination: {lane: offset}, with detour=True (v50): the route ends at one of those lane positions, whichever is
    the shortest drive. It may need no turn, or up to DESTINATION_TURNS turns and one permitted U-turn; every lane
    change and turn gets the usual checks."""
    diagnostics = diagnostics if diagnostics is not None else {}
    if detour and guide is None:
        # Lazy detour planning: take the cheapest way home on the lane graph,
        # realize it with the full geometric checks, and drop any lane change or
        # turn that fails those checks before asking the graph again.
        located = scene.locate(state)
        failures = scene.__dict__.setdefault('detour_failures', set())
        signature = (action, located[0], round(located[1]/5),
                     destination and tuple(sorted(destination))) if located else None
        if signature in failures:
            diagnostics.update(kind='detour_task',searched_states=0,rejections=[],
                reason='No detour was found from here on an earlier attempt')
            return None
        # v53: a trip to a place gives this wide search DESTINATION_WIDE_SECONDS, not 6 s: what it finds, it finds
        # in that time (the routes of v52 are unchanged), and a longer trip goes to the narrow search below.
        banned, deadline, total, rejections = set(), time.perf_counter()+(DESTINATION_WIDE_SECONDS if destination else 6.0), 0, []
        found, attempt, limited, use_merges = None, 0, False, True
        for attempt in range(1, 13):
            guide = dict(banned=frozenset(banned), rejected=set(), deadline=deadline, merges=use_merges)
            inner = {}
            found = plan_task(scene, state, inner, max_distance, max_states, action, True, guide, destination=destination)
            total += inner.get('searched_states', 0); rejections += inner.get('rejections', [])
            limited = limited or bool(inner.get('time_limited'))
            diagnostics.update(inner)
            if found or guide.get('no_path') or time.perf_counter() > deadline:
                break
            new = guide['rejected']-banned
            if not new:
                # A merge can stand in for a lane change the graph expected and
                # strand the guided search; try once more with ordinary changes only.
                if use_merges:
                    use_merges = False
                    continue
                break
            banned |= new
        diagnostics.update(searched_states=total, rejections=rejections[-200:], detour_attempts=attempt,
            banned_edges=len(banned), time_limited=limited or time.perf_counter() > deadline)
        if destination and not found:
            # v53: the wide search found nothing; mostly it ran out of time (it does on trips of 1.5 km and more:
            # every state tries lane changes and turns up to 150 m off the cheapest way, along the whole road
            # ahead), or the trip is longer than its 4 km. The narrow search
            # keeps to the cheapest lane-graph way: a lane is followed only while it is on that way, and only the
            # lane changes, turns and branches that cost nothing extra are tried, each lane change at every 5 m of
            # its lane, under the same checks. What fails is dropped and the graph is asked again. A round takes
            # a fraction of a second whatever the length of the trip, and the trip may be DESTINATION_REACH_M long.
            never = scene.__dict__.setdefault('lateral_never', set())     # lane changes that fit nowhere on their lane
            narrow, narrow_deadline, rounds = set(never), time.perf_counter()+STRICT_SECONDS, 0
            for rounds in range(1, STRICT_ROUNDS+1):
                guide = dict(banned=frozenset(narrow), rejected=set(), limited=set(), never=set(),
                             deadline=narrow_deadline, merges=True, strict=True)
                inner = {}
                found = plan_task(scene, state, inner, max_distance, max_states, action, True, guide, destination=destination)
                total += inner.get('searched_states', 0); rejections += inner.get('rejections', [])
                never |= guide['never']
                new = (guide['rejected'] | guide['limited'])-narrow
                if found or guide.get('no_path') or not new or time.perf_counter() > narrow_deadline:
                    break
                narrow |= new
            if found:
                diagnostics.update(inner)
            cut_short = time.perf_counter() > narrow_deadline or (rounds == STRICT_ROUNDS and bool(new))
            diagnostics.update(searched_states=total, rejections=rejections[-200:], narrow_rounds=rounds, narrow_found=bool(found),
                narrow_banned_edges=len(narrow), time_limited=not found and (diagnostics['time_limited'] or cut_short))
        if signature and not found and not diagnostics['time_limited']:
            failures.add(signature)
        return found
    diagnostics.update(kind=('detour_task' if detour else 'mapped_uturn_task' if action == 'u_turn' else 'mapped_turn_task'),
        searched_states=0,rejections=[])
    located = scene.locate(state)
    if not located:
        diagnostics['reason'] = 'Vehicle is not localized on a mapped lane'
        return None
    targets = set()
    strict = bool(detour and guide.get('strict'))
    if detour:
        max_distance, max_states = (DESTINATION_REACH_M if strict else 4000), 400
        targets = set(destination) if destination else _detour_targets(scene, located, state, action)
        banned = guide['banned']
        # A U-turn spot or goal lane that failed its checks stops being a goal.
        spots = ({p['source'] for c, p in scene.graph.safe_uturns.items() if ('turn', c) not in banned}
                 if action == 'u_turn' else set())
        goal_lanes = {k for k in targets if ('goal', k) not in banned}
        to_go = _detour_costs(scene, goal_lanes if destination else spots, goal_lanes | spots, 150., banned,
                              branches=bool(destination))
        reachable = set(to_go[0]) | set(to_go[1])
        if located[0] in to_go[0] and not strict:
            guide.update(_detour_guide(scene, to_go, located[0], located[1], 150., guide['banned'], action != 'u_turn'))
    else:
        reachable = _reachable(scene,action)
    if located[0] not in (to_go[0] if detour else reachable):
        if detour:
            guide['no_path'] = True
        diagnostics['reason'] = ('The mapped forward and adjacent-lane graph does not connect to a permitted U-turn entry'
            if action == 'u_turn' else 'The mapped forward and adjacent-lane graph does not connect to the requested exit')
        return None
    serial = itertools.count()
    queue = []
    turn_cost = 150. if detour else TURN_COST
    # Detour search is A*: straight-line distance to the target road never
    # overestimates the driving left, so it only reorders the search.
    def estimate(key, start, turned):
        if not detour:
            return 0.
        return max(0., to_go[1 if turned else 0].get(key, float('inf'))-start)
    def push(g, key, start, prefix, markers, preparations, turns):
        h = estimate(key, start, bool(turns))
        if h < float('inf'):
            heapq.heappush(queue, (g+h, next(serial), key, start, prefix, markers, preparations, turns, g))
    push(0., located[0], located[1], [], [], [], [])
    seen, best, best_cost = {}, None, float('inf')
    started = time.perf_counter()
    while queue and diagnostics['searched_states'] < max_states:
        # The vehicle may be moving while this runs: keep a found route rather
        # than polishing it, and report an unfinished search as search-limited.
        spent = time.perf_counter()-started
        limit = (1.0 if best else 3.0) if detour else (1.0 if best else (5.0 if action == 'u_turn' else 3.0))
        if strict and best:
            break       # the way followed has been realized; there is nothing to compare it with
        if spent > limit or (detour and time.perf_counter() > guide['deadline']):
            diagnostics['time_limited'] = True
            break
        _,_,key,start,prefix,markers,preparations,turns,cost = heapq.heappop(queue)
        if cost >= best_cost:
            continue
        # Detour states that reach the same lane position no cheaper are dropped
        # whatever their lane-change count (it is already part of the cost).
        signature = (key,bool(turns)) if detour else (key,len(preparations),len(turns))
        prior = seen.setdefault(signature,[])
        if any(offset<=start+.1 and value+(start-offset)<=cost+.25 and count<=len(turns)
               for offset,value,count in prior):
            continue
        prior.append((start,cost,len(turns)))
        diagnostics['searched_states'] += 1
        prefix_distance = float(arc(np.asarray(prefix))[-1]) if len(prefix)>1 else 0.
        lead, traveled = [], prefix_distance
        covered = set()
        for lane,begin,end in scene.topology.corridor(key,start,limit=max_distance-prefix_distance):
            node = scene.nodes[lane]
            if traveled + len(preparations)*20 >= best_cost:
                break
            if strict:
                # Follow this lane only as far as it is on a cheapest way to the goal. The cost of the way
                # through a lane never falls along a road, so past this point nothing ahead is on one.
                on_way = to_go[1 if turns else 0]
                if (traveled-prefix_distance+on_way.get(lane,float('inf'))-begin
                        > on_way.get(key,float('inf'))-start+STRICT_SLACK):
                    break
            # Entry lane, intersection and U-turn geometry are authorized by
            # the map policy, never by the language model or a nearby line.
            # Detour goal: back on the instruction's road after at least one turn.
            # v50 destination goal: this lane, at the arrival offset, with or without turns on the way.
            if (destination and lane in destination and node.kind == 'lane' and ('goal',lane) not in guide['banned']
                    and begin < destination[lane]-.5 and end >= destination[lane]-.05):
                try:
                    route = assemble(scene, lead+[(lane,begin,min(end,destination[lane]))],
                        None if prefix else state, prefix=prefix or None)
                    route['segments'] = markers+route['segments']
                    route['movements'] = scene.topology.describe(route['segments'])
                    finish = float(route['length'])
                    score = finish+20*len(preparations)+turn_cost*_turn_count(turns)
                    if score < best_cost:
                        route.update(authorized_maneuver=None,preparations=preparations,
                            approach_turns=[t['connector'] for t in turns],
                            task_steps=_destination_steps(preparations,turns,finish),
                            task_goal=dict(action=action,kind='destination',target_lane=lane,target_offset=float(destination[lane]),
                                preparatory_lane_changes=len(preparations),turns=_turn_count(turns),
                                branches=len(turns)-_turn_count(turns),
                                uturn=next((t['connector'] for t in turns if t['action'] == 'u_turn'),None)))
                        validate_intent(route,action,None)
                        route = validate_route(scene,route,action,finish)
                        best = (route,0.,finish,'destination')
                        best_cost = score
                except ValueError as error:
                    diagnostics['rejections'].append(dict(source=lane,goal='destination',reason=str(error)))
                    guide['rejected'].add(('goal',lane))
            if detour and not destination and turns and lane in targets and node.kind == 'lane':
                try:
                    stop = min(end, begin+8.)
                    route = assemble_tail(scene, lead+[(lane,begin,stop)], scene.continuation(lane, stop),
                        None if prefix else state, prefix=prefix or None)
                    route['segments'] = markers+route['segments']
                    route['movements'] = scene.topology.describe(route['segments'])
                    final = turns[-1]
                    finish = next(s for s in route['segments'] if s['node_id']==lane and s['start']>=final['end']-.1)['end']
                    score = finish+20*len(preparations)+turn_cost*len(turns)
                    if score < best_cost:
                        route.update(authorized_maneuver=None,preparations=preparations,
                            approach_turns=[t['connector'] for t in turns],
                            task_steps=_steps(preparations,final['start'],finish,lane,node.lane_index,lane,action,turns,detour=True),
                            task_goal=dict(action=action,kind='detour',entry_lane=lane,target_lane=lane,
                                connector=final['connector'],preparatory_lane_changes=len(preparations),turns=len(turns),
                                uturn=next((t['connector'] for t in turns if t['action'] == 'u_turn'),None)))
                        validate_intent(route,action,None)
                        route = validate_route(scene,route,action,finish)
                        best = (route,float(final['start']),float(finish),final['connector'])
                        best_cost = score
                except (ValueError, StopIteration) as error:
                    diagnostics['rejections'].append(dict(source=lane,goal='detour',reason=str(error)))
                    guide['rejected'].add(('goal',lane))
            for movement in ([] if detour and action != 'u_turn' else _goals(scene,lane,action)):
                connector,target = movement.connector,movement.target
                if detour and ('turn',connector) in guide['banned']:
                    continue
                if junction is not None and junction_of(scene, connector) != junction:
                    continue
                try:
                    required = lead+[(lane,begin,end),(connector,0,scene.nodes[connector].baseline.length),
                        (target,0,min(8,scene.nodes[target].baseline.length))]
                    route = assemble_tail(scene,required,
                        scene.continuation(target,min(8,scene.nodes[target].baseline.length)),
                        None if prefix else state,prefix=prefix or None)
                    route['segments'] = markers+route['segments']
                    route['movements'] = scene.topology.describe(route['segments'])
                    turn_segment = next(s for s in route['segments'] if s['node_id']==connector)
                    destination = next(s for s in route['segments'] if s['node_id']==target and s['start']>=turn_segment['end']-.1)
                    maneuver,finish = turn_segment['start'],destination['end']
                    if after_m is not None and maneuver < after_m-.5:
                        continue
                    score = finish+20*len(preparations)+TURN_COST*len(turns)
                    if score >= best_cost:
                        continue
                    route.update(authorized_maneuver=connector,preparations=preparations,
                        approach_turns=[t['connector'] for t in turns],
                        task_steps=_steps(preparations,maneuver,finish,lane,node.lane_index,target,action,turns),
                        task_goal=dict(action=action,entry_lane=lane,target_lane=target,
                            connector=connector,preparatory_lane_changes=len(preparations)))
                    validate_intent(route,action,connector)
                    route = validate_route(scene,route,action,finish)
                    best = (route,float(maneuver),float(finish),connector)
                    best_cost = score
                except ValueError as error:
                    diagnostics['rejections'].append(dict(source=lane,goal=connector,reason=str(error)))
                    if detour:
                        guide['rejected'].add(('turn',connector))
            # Change one lane at a time. Neutral corridors may span map
            # segments; no additional junction turn is part of an approach.
            sides = ('lane_change_left','lane_change_right') if detour else SIDES[action]
            for side in (sides if len(preparations) < 8 else ()):
                for target in scene.topology.lateral_options(lane,{'action':side}):
                    if target not in reachable or target in covered:
                        continue
                    if detour:
                        # Only lane changes on a near-cheapest way home.
                        layer = to_go[1 if turns else 0]
                        if ('lateral',lane,target) in guide['banned']:
                            continue
                        if strict:
                            # A change that costs nothing on the way followed: the lane beside this one is as near
                            # the goal as this lane is (the graph's lane change can be made in any lane of the road).
                            if layer.get(target,float('inf'))+20 > layer.get(lane,float('inf'))+STRICT_SLACK:
                                continue
                        elif layer.get(target,float('inf'))+20 > layer.get(lane,float('inf'))-begin+DETOUR_SLACK:
                            continue
                    changed = tried = False
                    # On the way the strict search follows, the change may begin anywhere along its lane.
                    for delay in (np.arange(0., max(.1, end-begin-14.9), 5.)[:60] if strict else (0.,10.)):
                        if changed:
                            break
                        offset = begin+delay
                        if offset >= end-.5:
                            continue
                        sections = lead+([(lane,begin,offset)] if delay else [])
                        try:
                            approach = _lead(scene,state,prefix,markers,sections)
                        except ValueError:
                            continue
                        tried = True
                        for length in (25.,20.,15.):
                            try:
                                if node.kind == 'lane' and _crosses_junction(scene, scene.section(
                                        lane, offset, min(node.baseline.length, offset+length))):
                                    raise ValueError('Lane change would overlap a mapped intersection')
                                curve,end_key,end_offset,proof = _transition(scene,
                                    approach['points'][-1],lane,offset,target,side,length)
                                if proof['lane_delta'] != DELTA[side]:
                                    continue
                                if _crosses_junction(scene,curve):
                                    raise ValueError('Lane change would overlap a mapped intersection')
                                points = approach['points']+curve[1:].tolist()
                                distance = float(arc(np.asarray(points))[-1])
                                merge_begin = float(arc(np.asarray(approach['points']))[-1]) if len(approach['points'])>1 else 0.
                                if distance >= max_distance:
                                    continue
                                prep = dict(action=side,start=merge_begin,end=distance,
                                    target=end_key,source_rank=scene.nodes[proof['entry_lane']].lane_index,
                                    target_rank=scene.nodes[proof['target_entry_lane']].lane_index,**proof)
                                next_markers = approach['segments']+[dict(node_id=lane,start=merge_begin,end=distance)]
                                push(distance+20*(len(preparations)+1)+turn_cost*_turn_count(turns),
                                    end_key,end_offset,points,next_markers,preparations+[prep],turns)
                                changed = True
                                # A later change into the same lane corridor reaches
                                # nothing this one does not; skip recomputing it.
                                covered.update(k for k,_,_ in scene.topology.corridor(end_key,end_offset,limit=max_distance))
                                break
                            except ValueError as error:
                                if length == 15:
                                    diagnostics['rejections'].append(dict(source=lane,target=target,reason=str(error)))
                    # v47: no room for an ordinary change before the junction. Merge
                    # into the adjacent lane's straight path, into the junction if needed.
                    if (not changed and (merges or (detour and guide.get('merges', True))) and node.kind == 'lane'
                            and end >= node.baseline.length-.01 and len(preparations) < 8):
                        offset = max(begin, node.baseline.length-12.)
                        try:
                            approach = _lead(scene,state,prefix,markers,lead+([(lane,begin,offset)] if offset > begin+.05 else []))
                            xy = np.asarray(approach['points'][-1],float)
                            h = tangent(node.baseline, Point(xy))
                            curve,end_key,end_offset,proof = straight_merge(scene,xy,h,lane,target)
                            if proof['lane_delta'] != DELTA[side]:
                                raise ValueError('Merge goes to the other side')
                            points = approach['points']+curve[1:].tolist()
                            distance = float(arc(np.asarray(points))[-1])
                            merge_begin = float(arc(np.asarray(approach['points']))[-1]) if len(approach['points'])>1 else 0.
                            if distance < max_distance:
                                prep = dict(action=side,start=merge_begin,end=distance,target=end_key,
                                    source_rank=node.lane_index,target_rank=scene.nodes[target].lane_index,**proof)
                                next_markers = approach['segments']+[dict(node_id=lane,start=merge_begin,end=distance)]
                                push(distance+20*(len(preparations)+1)+MERGE_COST+turn_cost*_turn_count(turns),
                                    end_key,end_offset,points,next_markers,preparations+[prep],turns)
                                changed = True
                                if strict:
                                    # The change the way asked for did not fit; a merge at the lane's end stands in
                                    # for it and may come out past what the way needed. If this round finds no
                                    # route, the next one is asked for a way without this change.
                                    guide['limited'].add(('lateral',lane,target))
                        except ValueError as error:
                            diagnostics['rejections'].append(dict(source=lane,target=target,reason='merge: '+str(error)))
                    if detour and not changed:
                        guide['rejected'].add(('lateral',lane,target))
                        if strict and tried and node.kind == 'lane' and begin < .5:
                            # Tried along the whole lane from its start: this change fits nowhere, whatever the trip.
                            guide['never'].add(('lateral',lane,target))
            # Detour: any native junction turn at the end of this lane, up to five.
            if detour and node.kind == 'lane' and end >= node.baseline.length-.01:
                # One permitted U-turn may be part of a detour for another action.
                uturns = action != 'u_turn' and not any(t['action'] == 'u_turn' for t in turns)
                edges = ([(m, True) for m in _detour_edges(scene,lane,uturns)]
                         if _turn_count(turns) < (DESTINATION_TURNS if destination else DETOUR_TURNS) else [])
                if destination:
                    # v50: toward a place, a fork or a bend that splits is a way on like any other.
                    edges += [(m, False) for m in _branch_edges(scene,lane)]
                layer = to_go[1 if turns else 0]
                def off_way(movement, turning, slack):
                    # Taking this turn costs more than `slack` above the cheapest way on from this lane.
                    return (end-begin+scene.nodes[movement.connector].baseline.length+(150. if turning else 0.)
                            +to_go[1].get(movement.target,float('inf')) > layer.get(lane,float('inf'))-begin+slack)
                if strict:
                    # A turn on the cheapest way that this state may not take (the turn limit, a second U-turn)
                    # is dropped for the next round, so the graph offers another way.
                    allowed = {m.connector for m, _ in edges}
                    guide['limited'].update(('turn',m.connector) for m in _detour_edges(scene,lane)
                                            if m.connector not in allowed and not off_way(m, True, STRICT_SLACK))
                for movement, turning in edges:
                    connector = movement.connector
                    if movement.target not in reachable or ('turn',connector) in guide['banned']:
                        continue
                    if off_way(movement, turning, STRICT_SLACK if strict else DETOUR_SLACK):
                        continue
                    try:
                        approach = _lead(scene,state,prefix,markers,
                            lead+[(lane,begin,end),(connector,0,scene.nodes[connector].baseline.length)])
                    except ValueError as error:
                        diagnostics['rejections'].append(dict(source=lane,goal=connector,reason=str(error)))
                        guide['rejected'].add(('turn',connector))
                        continue
                    segment = next(s for s in approach['segments'] if s['node_id']==connector)
                    distance = float(arc(np.asarray(approach['points']))[-1])
                    if distance >= max_distance:
                        continue
                    mark = {} if turning else {'branch':True}
                    if not turning and movement in _side_entries(scene,lane):
                        mark['side'] = 'left' if movement.lateral > 0 else 'right'
                    push(distance+20*len(preparations)+turn_cost*(_turn_count(turns)+(1 if turning else 0)),
                        movement.target,0.,approach['points'],approach['segments'],preparations,
                        turns+[dict(action=movement.action,connector=connector,start=segment['start'],end=segment['end'],**mark)])
            lead.append((lane,begin,end));traveled += end-begin
            if junction is not None and node.kind == 'connector' and junction_of(scene, lane) == junction:
                break
        # The corridor ended at a junction with no straight exit: one declared turn.
        if not detour and action == 'u_turn' and not turns and lead and lead[-1][2] >= scene.nodes[lead[-1][0]].baseline.length-.01:
            for movement in _approach_movements(scene,lead[-1][0]):
                if movement.target not in reachable:
                    continue
                connector = movement.connector
                try:
                    approach = _lead(scene,state,prefix,markers,lead+[(connector,0,scene.nodes[connector].baseline.length)])
                except ValueError as error:
                    diagnostics['rejections'].append(dict(source=lead[-1][0],goal=connector,reason=str(error)))
                    continue
                segment = next(s for s in approach['segments'] if s['node_id']==connector)
                distance = float(arc(np.asarray(approach['points']))[-1])
                if distance >= max_distance:
                    continue
                push(distance+20*len(preparations)+TURN_COST,movement.target,0.,
                    approach['points'],approach['segments'],preparations,
                    [dict(action=movement.action,connector=connector,start=segment['start'],end=segment['end'])])
    diagnostics['search_limited'] = bool(queue and diagnostics['searched_states']>=max_states)
    diagnostics['reason'] = (('Complete safe lane-change and junction U-turn route found' if action == 'u_turn'
        else 'Complete safe lane-change and junction route found') if best else
        'No complete route found within the mapped search area; safe lane changes were considered')
    return best


def with_reverse(scene, state, search, label, diagnostics=None, backs=(15.,25.,40.)):
    """Reverse along the current lane to make room when no forward sequence exists.

    `search(pose)` is the same checked forward planner used from a normal start.
    Returns (reverse_route, back_m, found), or None. The car has to be stopped
    before this phase runs; the reverse never leaves its lane or changes direction.
    """
    from .reversing import reverse
    diagnostics = diagnostics if diagnostics is not None else {}
    located = scene.locate(state)
    if not located:
        return None
    memo = scene.__dict__.setdefault('reverse_assist_failures',set())
    signature = (label,located[0],round(located[1]/3))
    if signature in memo:
        diagnostics['reverse_assist'] = 'previously_failed'
        return None
    started = time.perf_counter()
    for back in backs:
        if time.perf_counter()-started > 4.:
            diagnostics['reverse_assist'] = 'time_limited'
            return None
        try:
            route = reverse(scene,dict(state,speed=0),back)
            route = validate_route(scene,route,'reverse',route['length'])
        except ValueError as error:
            diagnostics.setdefault('reverse_rejections',[]).append(str(error))
            continue
        end = route['points'][-1]
        delta = np.asarray(route['points'][-1])-route['points'][-2]
        heading = float(np.arctan2(delta[1],delta[0])+np.pi)
        pose = dict(xy=end,heading=float(np.arctan2(np.sin(heading),np.cos(heading))),speed=0,
                    node_id=route['segments'][-1]['node_id'],target_speed_mps=state.get('target_speed_mps'))
        found = search(pose)
        if found:
            route['task_steps'] = [dict(action='reverse',start=0.,end=float(route['length']),
                label=f'Reverse {back:g} m along the current lane to make room')]
            diagnostics['reverse_assist'] = back
            return route,back,found
    memo.add(signature)
    diagnostics['reverse_assist'] = 'not_found'
    return None


def with_back_out(scene, state, search, label, diagnostics=None, room=(0., 15., 30., 45., 60., 80.), budget=7., keep=()):
    """v53: nothing that can be driven to leads anywhere, so back out of the dead end, then plan from there.

    `search(pose)` is the same checked forward planner used from a normal start. Each way out (reversing.back_out:
    along the mapped way in, across the intersections behind, to a stop clear of them on the first lane that
    leads back to the road network) is validated as a reverse route and tried in order; the first from which
    the search succeeds is used.
    A forward route that drives back into the dead end just left is not a way out: "turn right" from the lane
    the right-turn entry comes from would be that same entry again. Such a way is skipped, unless the step is
    a trip that ends in this dead end (`keep`: its goal lanes).
    Returns (reverse_route, back_m, found), or None.
    """
    from .reversing import back_out, dead_end, no_return
    diagnostics = diagnostics if diagnostics is not None else {}
    located = scene.locate(state)
    # Everything that can still be driven to from the car, when none of it leads anywhere.
    ahead = dead_end(scene, state) if located else None
    if ahead is None:
        diagnostics['back_out'] = 'a_way_forward_exists'
        return None
    memo = scene.__dict__.setdefault('back_out_failures', set())
    signature = (label, located[0], round(located[1]/3))
    if signature in memo:
        diagnostics['back_out'] = 'previously_failed'
        return None
    started, rejections = time.perf_counter(), []
    # Every way out with the shortest stop first; only then the same ways with more room behind the stop line.
    candidates = list(back_out(scene, dict(state, speed=0), room=room, rejections=rejections))
    order = sorted(range(len(candidates)), key=lambda i: (candidates[i]['back_out']['room_m'] > .01, i))
    for route in (candidates[i] for i in order):
        if time.perf_counter()-started > budget:
            diagnostics['back_out'] = 'time_limited'
            return None
        try:
            route = validate_route(scene, route, 'reverse', route['length'])
        except ValueError as error:
            rejections.append(str(error))
            continue
        delta = np.asarray(route['points'][-1])-route['points'][-2]
        heading = float(np.arctan2(delta[1], delta[0])+np.pi)
        pose = dict(xy=route['points'][-1], heading=float(np.arctan2(np.sin(heading), np.cos(heading))), speed=0,
                    node_id=route['segments'][-1]['node_id'], target_speed_mps=state.get('target_speed_mps'))
        found = search(pose)
        if found:
            # The dead end: what lies ahead of the car, and everything it backs along that leads nowhere else.
            trap = no_return(scene)
            dead = set(ahead) | {segment['node_id'] for segment in route['segments'] if segment['node_id'] in trap}
            if not dead & set(keep) and any(segment['node_id'] in dead for segment in found[0]['segments']):
                rejections.append(f"From {route['back_out']['onto_lane']} the planned route drives back into this dead end")
                diagnostics['back_out_returns'] = diagnostics.get('back_out_returns', 0)+1
                continue
            diagnostics['back_out'] = route['back_out']
            return route, float(route['length']), found
    if rejections:
        diagnostics['back_out_rejections'] = rejections[:6]
    memo.add(signature)
    diagnostics['back_out'] = 'not_found'
    return None

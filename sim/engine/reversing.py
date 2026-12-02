"""Ordinary reverse follows lane geometry; history is never a routing input."""
import heapq
import itertools
import math
import numpy as np
from shapely.strtree import STRtree
from .geometry import arc, clean, validate_path, angle_diff, reverse_clearance, footprint


def _areas(scene):
    """Mapped intersections and crosswalks, and how many of them are intersections."""
    cache = scene.__dict__.get('no_reverse_areas')
    if cache is None:
        junctions = list(getattr(scene.graph, 'junction_shapes', []))
        shapes = junctions + list(getattr(scene.graph, 'crosswalk_shapes', []))
        cache = scene.__dict__['no_reverse_areas'] = (STRtree(shapes) if shapes else None, len(junctions))
    return cache


def check_reverse_area(scene, route):
    """Safe mode: the reversing body may not newly enter an intersection or crosswalk.

    Areas the car already touches where it stopped are not counted; backing deeper
    into a new one is (NRS 484B.113: no backing into an intersection or over a crosswalk).
    """
    if getattr(scene, 'mode', 'exploration') != 'safe':
        return
    tree, junction_count = _areas(scene)
    if tree is None:
        return None
    points = np.asarray(route['points'], dtype=float)
    distances = arc(points)
    if distances[-1] < .05:
        return None
    sampled = np.r_[np.arange(0, distances[-1], .5), distances[-1]]
    xy = np.column_stack([np.interp(sampled, distances, points[:, i]) for i in (0, 1)])
    d = np.gradient(xy, axis=0)
    headings = np.arctan2(d[:, 1], d[:, 0])
    touching = set(int(i) for i in tree.query(footprint(xy[0], headings[0], 4.8, 2.0), predicate='intersects'))
    for i, (p, h) in enumerate(zip(xy[1:], headings[1:]), 1):
        hit = set(int(j) for j in tree.query(footprint(p, h, 4.8, 2.0), predicate='intersects')) - touching
        if hit:
            kind = 'an intersection' if min(hit) < junction_count else 'a crosswalk'
            # The last sample whose body stayed clear, and what lies behind it.
            return float(sampled[i-1]), kind
    return None
from .routes import trim


def _backward(scene, state, sections):
    """Points and segment markers of a path driven backward over `sections` [(key, from, to), from > to]."""
    points, markers = [], []
    length = 0.0
    for key, start, end in sections:
        part = scene.section(key, end, start)[::-1]
        if points:
            gap = float(np.linalg.norm(points[-1]-part[0]))
            if gap > 1:
                raise ValueError('The backward lane connection is disconnected')
            length += gap
        begin = length
        length += float(arc(part)[-1])
        points.extend(part)
        markers.append(dict(node_id=key, start=begin, end=length))
    return points, markers, length


def _from_pose(state, points, markers):
    """Start the backward path at the car's exact position; the small residual fades out over 10 m."""
    points = clean(points)
    original_arc = arc(points)
    offset = np.asarray(state['xy'])-points[0]
    if np.linalg.norm(offset)>.8:
        raise ValueError('The car is between lanes; a reverse must start inside its current lane')
    points += offset * np.maximum(0,1-arc(points)/10)[:,None]**3
    points[0] = state['xy']
    corrected_arc = arc(points)
    markers = [{**s, 'start':float(np.interp(s['start'],original_arc,corrected_arc)),
                'end':float(np.interp(s['end'],original_arc,corrected_arc))} for s in markers]
    return points, markers


def reverse(scene, state, distance, shorten=False):
    located = scene.locate(state)
    if not located:
        raise ValueError('No current lane is available for reversing; use an explicit turnaround for recovery')
    sections = list(scene.topology.reverse_corridor(*located, limit=distance+.1))
    points, markers, length = _backward(scene, state, sections)
    if len(points)<2 or length < distance-.02:
        raise ValueError(f'Only {length:.1f} m of continuous lane is available behind the car; '
                         'reversing farther would require a turn, lane change, ambiguous split or leaving the map')
    points, markers = _from_pose(state, points, markers)
    route = trim(dict(points=points.tolist(), segments=markers), distance)
    valid, reason = validate_path(route['points'])
    if not valid:
        raise ValueError(reason)
    delta = np.asarray(route['points'][1])-route['points'][0]
    body = math.atan2(delta[1],delta[0])+math.pi
    if abs(angle_diff(body,state['heading']))>.35:
        raise ValueError('No reverse path preserves the current vehicle heading')
    if not reverse_clearance(route, scene.graph.surface):
        raise ValueError('The full vehicle cannot reverse within the mapped road surface')
    blocked = check_reverse_area(scene, route)
    if blocked:
        clear, kind = blocked
        # An explicit reverse stops short of the area; a reverse that only
        # makes room for another maneuver must have its full length.
        if not shorten or clear < 1.:
            raise ValueError(f'Reversing this far would back into {kind}')
        route = trim(route, clear)
        route['reverse_limited'] = dict(requested_m=float(distance), allowed_m=round(clear, 2), behind=kind)
    route.update(reverse=True, retrace_history=False, geometry_source='current_lane_reverse',
                 movements=scene.topology.describe(route['segments']))
    return route


# ---- v53: backing out of a dead end ---------------------------------------------------------------------------
# A dead-end lane that is entered by a turn has nothing behind it but the intersection it was entered through.
# The v46 rule (never reverse into an intersection) left a car there for good: it could not go on and was not
# allowed back. The one exception: where nothing can be reached by driving forward, the car may back out along a
# mapped way into that lane (the connector a car drives to enter it), across the intersection behind it, and stop
# on the lane before it, its whole body clear of every intersection and crosswalk. The path is the map's own
# connector driven backward: no geometry is invented, the body stays on mapped lane surface exactly as for any
# reverse, and the car never stops inside an intersection.
# A dead end is often deeper than one lane. A hotel forecourt is mapped as a way in that fans out into kerb lanes
# and has no way out: the lane before the forecourt's own intersection is part of the dead end too. So the
# back-out does not stop on the first lane it reaches, but on the first lane from which driving forward leads
# back to the road network (no_return), and it crosses every intersection in between. It also goes on across a
# second intersection where the map leaves a link between two of them that is too short to stop on. The way that
# crosses the fewest intersections is taken first.
BACK_OUT_MAX_M = 300.     # the dead end behind the car, the intersections on the way, and the stop beyond them
DEAD_END_REACH_M = 400.   # a dead end is no farther ahead than this; beyond it the road "goes on"
CLEAR_M = 3.4             # stop no closer than this to the end of the lane backed into: the front is 1 m outside
ROOM_M = 100.             # how much of that lane a back-out may use (a turn bay needs room for the lane changes out of it)
# Which mapped way in is backed along first. Right-hand traffic: straight back, then the entry from the near
# side of the cross street (a right turn in), and only then the entry that crosses the oncoming lanes.
ENTRY_ORDER = {'go_straight': 0, 'turn_right': 1, 'turn_left': 2}
ENTRY_WORD = {'go_straight': 'straight-on', 'turn_right': 'right-turn', 'turn_left': 'left-turn'}


def _drive_graph(scene):
    """Where the planner can drive to from each lane and connector: {key: [(next key, is a lane change)]}.

    The planner's own steps and nothing else: the lane's continuation, an adjacent lane, a native turn, a
    permitted U-turn, a fork, and a mapped side entry. Geometry is not checked here.
    """
    # Kept with the topology it was read from: tests rebuild the topology of a cached scene.
    cache = scene.topology.__dict__.get('drive_graph')
    if cache is None:
        from .safe_task import _detour_edges, _branch_edges, _lateral_ok
        topology, nodes = scene.topology, scene.nodes
        cache = {key: [] for key in nodes}
        for key in nodes:
            nexts = [(k, False) for k in topology.forward.get(key, [])[:1]]
            if _lateral_ok(scene, key):
                nexts += [(k, True) for side in ('lane_change_left', 'lane_change_right')
                          for k in topology.lateral_options(key, {'action': side})]
            for move in _detour_edges(scene, key) + _branch_edges(scene, key):
                nexts.append((move.connector, False))
                if (move.target, False) not in cache.setdefault(move.connector, []):
                    cache[move.connector].append((move.target, False))
            for item in nexts:
                if item[0] in nodes and item not in cache[key]:
                    cache[key].append(item)
        scene.topology.__dict__['drive_graph'] = cache
    return cache


def no_return(scene):
    """The lanes and connectors from which driving forward never leads back to the road network.

    The road network is the largest set of lanes that can all be driven to from one another (on the Las Vegas
    map 1,360 of the 2,039 lanes). A lane outside it either still leads into it, or it does not: a forecourt, a
    car-park aisle, a road the map cuts off. Those are returned. The set is closed: whatever can be driven to
    from one of its lanes is in it as well.
    """
    cache = scene.topology.__dict__.get('no_return')
    if cache is None:
        graph = _drive_graph(scene)
        incoming = {}
        for key, nexts in graph.items():
            for other, _ in nexts:
                incoming.setdefault(other, []).append(key)
        # Strongly connected components (Kosaraju, without recursion).
        order, seen = [], set()
        for first in graph:
            if first in seen:
                continue
            seen.add(first)
            stack = [(first, iter(graph[first]))]
            while stack:
                key, rest = stack[-1]
                for other, _ in rest:
                    if other not in seen:
                        seen.add(other)
                        stack.append((other, iter(graph[other])))
                        break
                else:
                    order.append(key)
                    stack.pop()
        network, placed = [], set()
        for first in reversed(order):
            if first in placed:
                continue
            placed.add(first)
            members, stack = [], [first]
            while stack:
                key = stack.pop()
                members.append(key)
                for other in incoming.get(key, []):
                    if other not in placed:
                        placed.add(other)
                        stack.append(other)
            if len(members) > len(network):
                network = members
        leads_back, stack = set(network), list(network)
        while stack:
            for other in incoming.get(stack.pop(), []):
                if other not in leads_back:
                    leads_back.add(other)
                    stack.append(other)
        cache = scene.topology.__dict__['no_return'] = frozenset(graph) - leads_back
    return cache


def dead_end(scene, state, reach=DEAD_END_REACH_M):
    """Everything that can still be driven to from the car, when none of it leads anywhere; else None.

    A dead end is: the car's lane is one from which driving forward never leads back to the road network
    (no_return: lane changes, turns, forks and permitted U-turns included), and all that can still be driven to
    ends within `reach` metres. A road that goes on for longer than that is not a dead end, wherever it leads.
    So a lane that ends beside a lane that goes on is not one (change lanes), and neither is the middle lane of
    a road that is cut off after the next light while another lane of that road can still turn at the light.
    A forecourt whose kerb lanes fork and all end is one, from its first lane on.
    """
    located = scene.locate(state)
    if not located or located[0] not in no_return(scene):
        return None
    graph, nodes = _drive_graph(scene), scene.nodes
    # Metres driven when the front reaches the start of each lane; a lane beside starts where this one does.
    begins, heap = {located[0]: -float(located[1])}, [(-float(located[1]), located[0])]
    while heap:
        driven, key = heapq.heappop(heap)
        if driven > begins[key]:
            continue
        end = driven + float(nodes[key].baseline.length)
        if end > reach:
            return None                 # the road goes on beyond `reach`
        for other, beside in graph[key]:
            value = driven if beside else end
            if value < begins.get(other, math.inf):
                begins[other] = value
                heapq.heappush(heap, (value, other))
    return set(begins)


def no_way_forward(scene, state, reach=DEAD_END_REACH_M):
    """True when nothing can be reached by driving forward, lane changes included (see dead_end)."""
    return dead_end(scene, state, reach) is not None


def _real_intersection(scene, connector):
    """The id of the intersection a connector crosses, or None where it only joins two stretches of road.

    nuPlan types 0, 1, 2 (default, traffic light, stop sign) are intersections; 3, 4, 5 (lane branch, lane merge,
    pass-through) are joins, as in junction_index.
    """
    fid = getattr(scene.graph, 'connector_junction', {}).get(connector)
    info = getattr(scene.graph, 'junction_info', {}).get(fid)
    return fid if info and info['type'] in (0, 1, 2) else None


def crossing_words(info):
    """What a back-out crosses, for the sentence shown with the step."""
    n = info.get('intersections', 1)
    if n == 1:
        return 'across the intersection'
    return f'across {n} intersections' if n else 'through the road join'


def back_out_words(info):
    """The parts of the sentence shown with a back-out: what it crosses, along what, and why it goes that far."""
    several = len(info.get('connectors', [])) > 1
    why = {lane['why'] for lane in info.get('lanes_between', [])}
    one = len(info.get('lanes_between', [])) == 1
    subject = 'The lane on the way' if one else 'The lanes on the way'
    reason = ''
    if why == {'leads_nowhere'}:
        reason = f" {subject} only lead{'s' if one else ''} into this dead end."
    elif why == {'too_short'}:
        reason = f" {subject} {'is' if one else 'are'} too short to stop on."
    elif why:
        reason = f" {subject} are too short to stop on or only lead into this dead end."
    if info.get('room_m', 0) > 1:
        reason += f" It stops {info['room_m']:.0f} m farther back, to leave room for the lane changes out of that lane."
    return dict(crossing=crossing_words(info), it='them' if info.get('intersections', 1) > 1 else 'it', reason=reason,
                entry='along the mapped way in' if several else f"along the mapped {info['entry_kind']} entry")


def room_to_leave(scene, lane, per_change=22., most=80.):
    """Metres to stop back from the end of the lane backed onto, so that the car can change lanes out of it.

    A turn bay into a forecourt has no way on of its own: its turn leads back into the dead end. The nearest lane
    beside it with an exit that leads to the road network is n lane changes away, and each needs room (measured
    on the Bellagio turn bay at 20 km/h: three changes and then straight on need 62 m, not 45).
    """
    trap, topology, edges, nodes = no_return(scene), scene.topology, scene.graph.edges, scene.nodes
    leads_on = lambda key: any(m.action != 'u_turn' and m.target not in trap for m in topology.by_lane.get(key, []))
    seen, row, changes = {lane}, [lane], 0
    while row and not any(leads_on(key) for key in row):
        row = [other for key in row for other, relation in edges.get(key, {}).items()
               if relation in ('left', 'right') and other in nodes and other not in seen and not seen.add(other)]
        changes += 1
    return min(most, per_change * changes) if row else 0.


def _entries(scene, key=None):
    """The mapped ways into a lane, the one to back out along first; without a lane, {connector: its movement}."""
    # Kept with the topology it was read from: tests rebuild the topology of a cached scene.
    cache = scene.topology.__dict__.get('lane_entries')
    if cache is None:
        cache = {}
        for moves in scene.topology.by_lane.values():
            for m in moves:
                if m.action in ENTRY_ORDER and m.connector in scene.graph.native_ids:
                    cache.setdefault(m.target, []).append(m)
        # A lane the road gains inside an intersection may have no other mapped way in than its side entry.
        for moves in getattr(scene.topology, 'side_entries', {}).values():
            for m in moves:
                if m.action in ENTRY_ORDER and m.connector in scene.graph.native_ids:
                    cache.setdefault(m.target, []).append(m)
        for moves in cache.values():
            moves.sort(key=lambda m: (ENTRY_ORDER[m.action], abs(m.lateral), m.connector))
        scene.topology.__dict__['lane_entries'] = cache
        scene.topology.__dict__['entry_moves'] = {m.connector: m for moves in cache.values() for m in moves}
    return scene.topology.__dict__['entry_moves'] if key is None else cache.get(key, [])


def entry_word(scene, move):
    """How a mapped way into a lane is named in a step."""
    side = any(move in moves for moves in getattr(scene.topology, 'side_entries', {}).values())
    return 'side' if side else ENTRY_WORD[move.action]


def back_out(scene, state, room=(0.,), limit=BACK_OUT_MAX_M, rejections=None):
    """Yield each checked way to back out of the dead end the car is in, the preferred one first.

    A way is: back along the lane, then along a mapped entry across the intersection behind it, and so on, to a
    stop on the first lane from which driving forward leads back to the road network. `room` adds metres to the
    stop (a later lane change may need them). The caller decides whether backing out is allowed at all
    (no_way_forward) and validates the route it uses.
    """
    located = scene.locate(state)
    if not located:
        return
    rejections = rejections if rejections is not None else []
    tree, _ = _areas(scene)
    topology, nodes = scene.topology, scene.nodes
    trap, entry_moves = no_return(scene), _entries(scene)

    def clear(xy, heading):
        return tree is None or not len(tree.query(footprint(xy, heading, 4.8, 2.0, .3), predicate='intersects'))

    def stops(sections):
        """Where on the last lane of `sections` the stopped body touches no intersection and no crosswalk."""
        try:
            points, markers, _ = _backward(scene, state, sections)
            if len(points) < 2:
                return None
            points, markers = _from_pose(state, points, markers)
        except ValueError as error:
            rejections.append(str(error))
            return None
        distances = arc(points)
        sampled = np.arange(markers[-1]['start'] + CLEAR_M, distances[-1] + 1e-6, .5)
        if not len(sampled):
            return None
        at = lambda d: np.column_stack([np.interp(np.clip(d, 0, distances[-1]), distances, points[:, i]) for i in (0, 1)])
        facing = at(sampled - .5) - at(sampled + .5)          # the body faces opposite to the way it moves
        ok = [float(d) for d, xy, h in zip(sampled, at(sampled), np.arctan2(facing[:, 1], facing[:, 0])) if clear(xy, h)]
        return (sections, points, markers, ok) if ok else None

    def ways(key, start, sections, length, crossed, depth):
        if length > limit or depth > 16:
            return
        if nodes[key].kind != 'lane':
            move = entry_moves.get(key)
            if move is None:
                return
            if start > 1e-5:
                sections, length = sections + [(key, start, 0.)], length + start
            yield from ways(move.source, nodes[move.source].baseline.length, sections, length, True, depth + 1)
            return
        # Stop only where driving forward leads back to the road network: a lane of the dead end is backed
        # along in full, like the car's own.
        if crossed and key not in trap:
            low = max(0., start - ROOM_M)
            found = stops(sections + [(key, start, low)])
            if found:
                yield found
                return
            if low > 0:
                return          # a long lane with nowhere to stop clear: not a way out
        if start > 1e-5:
            sections, length = sections + [(key, start, 0.)], length + start
        for move in _entries(scene, key):
            yield from ways(move.connector, nodes[move.connector].baseline.length, sections, length, crossed, depth + 1)

    def real(markers):
        """How many intersections a way crosses (road joins are not counted)."""
        fids = (_real_intersection(scene, m['node_id']) for m in markers if nodes[m['node_id']].kind != 'lane')
        return len({fid for fid in fids if fid is not None})

    # The way that crosses the fewest intersections first; among equals, the order of the entries.
    found = list(itertools.islice(ways(located[0], located[1], [], 0., False, 0), 24))
    for sections, points, markers, ok in sorted(found, key=lambda way: real(way[2])):
        done = set()
        # `room` may depend on the lane backed onto (room_to_leave).
        for extra in (room(sections[-1][0]) if callable(room) else room):
            stop = next((d for d in ok if d >= ok[0] + extra - 1e-6), None)
            if stop is None or stop in done or stop > limit:
                continue
            done.add(stop)
            try:
                route = trim(dict(points=points.tolist(), segments=markers), stop)
                valid, reason = validate_path(route['points'])
                if not valid:
                    raise ValueError(reason)
                delta = np.asarray(route['points'][1]) - route['points'][0]
                if abs(angle_diff(math.atan2(delta[1], delta[0]) + math.pi, state['heading'])) > .35:
                    raise ValueError('No reverse path preserves the current vehicle heading')
                if not reverse_clearance(route, scene.graph.surface):
                    raise ValueError('The full vehicle cannot back out within the mapped road surface')
            except ValueError as error:
                rejections.append(str(error))
                continue
            crossing = [m for m in route['segments'] if nodes[m['node_id']].kind != 'lane']
            if not crossing or nodes[route['segments'][-1]['node_id']].kind != 'lane':
                continue
            # The mapped way into the dead-end lane itself: the first connector backed along.
            entry = entry_moves[crossing[0]['node_id']]
            count = real(route['segments'])
            named = lambda m: 'intersection' if _real_intersection(scene, m['node_id']) is not None else 'road join'
            steps, between, last = [], [], len(route['segments']) - 1
            for i, m in enumerate(route['segments']):
                key, span = m['node_id'], dict(action='reverse', start=float(m['start']), end=float(m['end']))
                if nodes[key].kind != 'lane':
                    move = entry_moves[key]
                    label = (f"Back out across the intersection along the mapped {entry_word(scene, move)} entry"
                             if _real_intersection(scene, key) is not None else
                             f"Back through the road join along the mapped {entry_word(scene, move)} connector")
                    steps.append(dict(span, connector=key, source=move.target, target=move.source, label=label))
                elif i == last:
                    steps.append(dict(span, end=float(route['length']), label=f'Reverse clear of the {named(crossing[-1])} and stop'))
                elif not any('connector' in step for step in steps):
                    # The lane of the dead end the car stands in.
                    if span['end'] > .5:
                        steps.append(dict(span, start=0., label=f'Reverse along this dead-end lane to the {named(crossing[0])} behind it'))
                else:
                    why = 'leads_nowhere' if key in trap else 'too_short'
                    between.append(dict(lane=key, length_m=round(span['end'] - span['start'], 2), why=why))
                    steps.append(dict(span, lane=key, label='Keep reversing along the next lane: ' + (
                        'it only leads into this dead end' if key in trap else 'it is too short to stop on')))
            route.update(reverse=True, retrace_history=False, geometry_source='dead_end_back_out',
                         movements=[dict(connector=m['node_id'], source=entry_moves[m['node_id']].source,
                                         target=entry_moves[m['node_id']].target, action=entry_moves[m['node_id']].action,
                                         road_bend=entry_moves[m['node_id']].road_bend, start=m['start'], end=m['end'])
                                    for m in crossing],
                         task_steps=steps,
                         back_out=dict(from_lane=route['segments'][0]['node_id'], onto_lane=route['segments'][-1]['node_id'],
                                       connectors=[m['node_id'] for m in crossing], intersections=count,
                                       lanes_between=between,
                                       entry=entry.connector, entry_kind=entry_word(scene, entry),
                                       length_m=round(float(route['length']), 2),
                                       intersection_from_m=round(float(crossing[0]['start']), 2),
                                       on_lane_from_m=round(float(route['segments'][-1]['start']), 2),
                                       room_m=round(stop - ok[0], 2)))
            yield route

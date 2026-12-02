"""Map-grounded planning policy, independent of language and route selection.

Ordinary routes use native lanes/connectors. The only synthesized junction
geometry is an explicit U-turn from the innermost lane at a mapped intersection.
This is a geometric policy; no traffic-light or sign permission is inferred.
"""
import math
import numpy as np
from shapely.geometry import Point, LineString, box
from shapely.ops import unary_union
from shapely.strtree import STRtree
from shapely.prepared import prep
from .geometry import RoadGraph, RoadNode, tangent, angle_diff, footprint, arc
from .continuity import connection_geometry


def mode(value):
    value = 'safe' if value is None else value
    if value not in ('safe', 'exploration'):
        raise ValueError('Unknown driving mode')
    return value


def innermost(node, groups):
    lanes = groups.get(node.lane_group, [])
    return bool(node.kind == 'lane' and lanes and node.lane_index is not None and
                all(n.lane_index is not None for n in lanes) and
                node.lane_index == min(n.lane_index for n in lanes))


def build_graph(nodes, edges, junctions):
    graph = RoadGraph(nodes, {k: dict(v) for k, v in edges.items()})
    graph.native_ids = frozenset(graph.nodes)
    graph.original_surface = graph.surface
    graph.safe_uturns, graph.uturn_surfaces = {}, {}
    graph.junction_shapes = list(junctions)
    graph.disallowed_uturns = set()
    ends = [Point(n.baseline.coords[-1]) for n in nodes if n.kind == 'lane']
    starts = [Point(n.baseline.coords[0]) for n in nodes if n.kind == 'lane']
    lanes = [n for n in nodes if n.kind == 'lane']
    end_tree, start_tree = STRtree(ends), STRtree(starts)
    shared = {}
    for index, junction in enumerate(junctions):
        incoming = [lanes[int(i)] for i in end_tree.query(junction.buffer(2), predicate='intersects')]
        outgoing = [lanes[int(i)] for i in start_tree.query(junction.buffer(2), predicate='intersects')]
        for source in incoming:
            for target in outgoing:
                if source.lane_group == target.lane_group:
                    continue
                angle, lateral = connection_geometry(source, target)
                if abs(angle) >= math.radians(155) and lateral > 0:
                    shared[(source.key, target.key)] = (index, junction)

    # Even a native U-turn must obey the same entry-lane and junction policy.
    native_uturn_sources = set()
    for source in lanes:
        for connector, relation in list(graph.edges.get(source.key, {}).items()):
            if relation != 'forward' or graph.nodes[connector].kind != 'connector':
                continue
            for target, rel in graph.edges.get(connector, {}).items():
                end = graph.nodes[target]
                if rel != 'forward' or end.kind != 'lane':
                    continue
                angle, _ = connection_geometry(source, end)
                if abs(angle) < math.radians(150):
                    continue
                pair = shared.get((source.key, target))
                if not pair or not innermost(source, graph.lane_groups):
                    graph.edges[source.key].pop(connector, None)
                    graph.disallowed_uturns.add(connector)
                    continue
                index, junction = pair
                curve = graph.nodes[connector].baseline
                if curve.intersection(junction).length < min(2., curve.length * .2):
                    graph.edges[source.key].pop(connector, None)
                    graph.disallowed_uturns.add(connector)
                    continue
                graph.safe_uturns[connector] = dict(source=source.key, target=target,
                    junction_index=index, entry_lane_index=source.lane_index,
                    innermost_lane=True, generated=False)
                graph.uturn_surfaces[connector] = unary_union([junction, source.polygon,
                    end.polygon, graph.nodes[connector].polygon]).buffer(.05)
                native_uturn_sources.add(source.key)

    # This exception never creates straight, left or right junction links.
    from .recovery import curve as turnaround_curve
    added = []
    # Prefer the nearest opposing lane; when that gap is too tight for the turning
    # radius, the next lane outward may fit. The body checks below are unchanged.
    linked = set()
    def nearest_first(item):
        (source_key, target_key), _ = item
        return source_key, graph.nodes[target_key].lane_index if graph.nodes[target_key].lane_index is not None else 99, target_key
    for (source_key, target_key), (index, junction) in sorted(shared.items(), key=nearest_first):
        source, target = graph.nodes[source_key], graph.nodes[target_key]
        if source_key in linked or source_key in native_uturn_sources or not innermost(source, graph.lane_groups):
            continue
        a, b = source.baseline.coords[-1], target.baseline.coords[0]
        surface = unary_union([junction, source.polygon, target.polygon]).buffer(.05)
        found = turnaround_curve(a, tangent(source.baseline, a), b, tangent(target.baseline, b), surface)
        if not found:
            continue
        points, curvature = found
        line = LineString(points)
        if line.intersection(junction).length < min(2., line.length * .2):
            continue
        linked.add(source_key)
        key = 'J_UTURN_' + source_key + '_' + target_key
        added.append(RoadNode(key, line.buffer(1.2).intersection(surface), line, 'connector'))
        graph.edges.setdefault(source_key, {})[key] = 'forward'
        graph.edges[key] = {target_key: 'forward'}
        graph.safe_uturns[key] = dict(source=source_key, target=target_key,
            junction_index=index, entry_lane_index=source.lane_index, innermost_lane=True,
            generated=True, max_curvature=curvature)
        graph.uturn_surfaces[key] = surface
    graph.nodes.update({n.key: n for n in added})
    graph.generated_junction_links = len(added)
    graph.mode = 'safe'
    return graph


def validate_route(scene, route, action, completion=0):
    """Check actual samples, provenance and vehicle body, then bound neutral tail.

Cannot turn a rejected maneuver into success by trimming it. Only a continuation
strictly beyond its required completion may be shortened for map clearance.
"""
    from .routes import trim
    graph = scene.graph
    segments = route.get('segments', [])
    authorized = route.get('authorized_maneuver')
    goal = route.get('task_goal') or {}
    # A detour for another instruction may include one permitted U-turn spot;
    # it gets exactly the checks the U-turn instruction itself gets.
    uturn_key = goal.get('uturn') if goal.get('kind') in ('detour', 'destination') else (authorized if action == 'u_turn' else None)
    exception = graph.safe_uturns.get(uturn_key) if uturn_key else None
    for segment in segments:
        key = segment['node_id']
        if key in graph.disallowed_uturns or (key not in graph.native_ids and not (exception and key == uturn_key)):
            raise ValueError('Safety mode rejects a non-native or unauthorized road connection: ' + key)
    if route.get('junction_replan') or route.get('retrace_history'):
        raise ValueError('Safety mode rejects a free-form junction retarget or history turnaround')
    for movement in route.get('movements', []):
        if movement['action'] == 'u_turn' and (movement['connector'] != uturn_key or not exception):
            raise ValueError('A U-turn needs an innermost mapped junction entry')
    curve = np.asarray(route['points'], dtype=float)
    distances = arc(curve)
    # Do not create a 1e-15 m final interval: its zero derivative invents a
    # sideways vehicle heading and falsely rejects an otherwise legal reverse.
    sampled_d = np.r_[np.arange(0, distances[-1]-1e-5, .5), distances[-1]]
    sampled = np.column_stack([np.interp(sampled_d, distances, curve[:,i]) for i in (0,1)])
    derivative = np.gradient(sampled, axis=0)
    headings = np.arctan2(derivative[:,1], derivative[:,0])
    bounds = LineString(sampled).bounds
    local = box(bounds[0]-4, bounds[1]-4, bounds[2]+4, bounds[3]+4)
    # Same containment test over the whole mapped surface; prepared once per scene
    # because clipping it for every candidate dominates long task searches.
    surface = scene.__dict__.get('prepared_original_surface')
    if surface is None:
        surface = scene.__dict__['prepared_original_surface'] = prep(graph.original_surface)
    exception_surface = prep(unary_union([graph.original_surface.intersection(local),
        graph.uturn_surfaces[uturn_key]])) if exception else None
    exception_segment = next((s for s in segments if s['node_id'] == uturn_key), None) if exception else None
    laterals = route.get('preparations') or ([route.get('lane_change') or route.get('preparation')] if route.get('lane_change') or route.get('preparation') else [])
    previous_end = 0.
    for lateral in laterals:
        for field in ('source_corridor','target_corridor'):
            if lateral.get(field) not in graph.native_ids:
                raise ValueError('Lane changes must connect original mapped lanes')
        if route.get('task_goal'):
            source,target = scene.nodes[lateral['entry_lane']],scene.nodes[lateral['target_entry_lane']]
            if route['task_goal'].get('kind') == 'destination':
                # v50: a route to a place may change lanes before or after its turns; each change is
                # still one adjacent lane of the same road, in order.
                if (route['task_goal'].get('action') != action or source.lane_group != target.lane_group
                        or target.lane_index-source.lane_index not in (-1,1) or lateral['start'] < previous_end-.05):
                    raise ValueError('A route to a place may only use adjacent lane changes, one after another')
                previous_end = lateral['end']
                continue
            detour = route['task_goal'].get('kind') == 'detour'
            goal_key = route['task_goal'].get('connector') if detour else authorized
            goal_segment = next((s for s in segments if s['node_id'] == goal_key), None)
            delta = target.lane_index-source.lane_index
            allowed = (-1,1) if detour else {'u_turn':(-1,1),'turn_left':(-1,),'turn_right':(1,),'go_straight':(-1,1)}.get(action,())
            if (route['task_goal'].get('action') != action or not goal_segment or (action == 'u_turn' and not detour and not exception_segment)
                    or source.lane_group != target.lane_group or delta not in allowed
                    or lateral['start'] < previous_end-.05 or lateral['end'] > goal_segment['start']-.05):
                raise ValueError('Task preparation must finish permitted adjacent changes before the junction')
            previous_end = lateral['end']
    # v47 late merge: the shift itself may cross intersection area that the
    # lane wireframe leaves uncovered; it is checked against the drivable surface.
    merges = [l for l in laterals if l.get('kind') == 'merge']
    if merges:
        from .merge import drivable
        merge_surface = drivable(scene)
    first_bad, max_error = None, 0.
    initial_residual = (scene.nodes[segments[0]['node_id']].baseline.distance(Point(curve[0])) if segments else 0.)
    for i, (d, xy, h) in enumerate(zip(sampled_d, sampled, headings)):
        active = [s for s in segments if s['start']-.1 <= d <= s['end']+.1]
        if not active and segments:
            closest = min(segments, key=lambda s: min(abs(d-s['start']), abs(d-s['end'])))
            active = [closest]
        is_lateral = any(lateral['start']-.1 <= d <= lateral['end']+.1 for lateral in laterals)
        is_exception = bool(exception_segment and exception_segment['start']-2.5 <= d <= exception_segment['end']+2.5)
        if not is_lateral and not is_exception:
            # Segment metadata cannot launder a hand-drawn curve as a mapped turn.
            error = min((scene.nodes[s['node_id']].baseline.distance(Point(xy)) for s in active), default=math.inf)
            max_error = max(max_error, error)
            allowance = .8 + min(2.2, initial_residual) * max(0, 1-d/15)**3
            if error > allowance:
                raise ValueError(f'Path leaves its declared mapped lane ({error:.2f} m)')
        in_merge = any(l['start']-.1 <= d <= l['end']+2.5 for l in merges)
        permitted = exception_surface if is_exception else (merge_surface if in_merge else surface)
        if not permitted.covers(footprint(xy, h, 4.8, 2.0)):
            first_bad = i
            break
    if first_bad is not None:
        safe_end = sampled_d[max(0, first_bad-1)]
        if route.get('reverse') or safe_end <= max(.5, float(completion)+.1):
            raise ValueError('Full vehicle footprint cannot complete this maneuver inside the permitted mapped surface')
        route = trim(route, float(safe_end))
        route['stop_context'] = dict(kind='map_end', available_actions=[],
            reason='Stop with the whole vehicle inside the mapped lane')
        route['boundary_reason'] = 'Safety mode keeps the full vehicle inside mapped space'
    route['safety'] = dict(mode='safe', native_only=not bool(exception and exception['generated']),
        footprint_checked=True, max_lane_residual_m=round(max_error,4), uturn=exception,
        permission='map_geometry_only')
    if exception:
        route['geometry_source'] = 'junction_uturn' if exception['generated'] else 'mapped_uturn'
    return route

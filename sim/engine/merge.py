"""Late lateral merge into an adjacent lane's own mapped path (v47).

The nuPlan wireframe sometimes omits a movement that exists on the real road
(Scene 01: the left-turn lane can also go straight there). Safe mode does not
invent the missing connection. It shifts into the adjacent lane's mapped path
instead, even at the stop line or inside the intersection: a traffic-rule
nicety (no lane change in a junction, room before the stop line) yields to
reaching the goal, while geometry stays strict: a smooth, parallel shift, the
whole car on drivable map surface, and never over an opposing-traffic lane.
"""
import math
import numpy as np
from shapely.geometry import LineString, Point
from shapely.ops import unary_union
from shapely.prepared import prep
from .geometry import clean, arc, footprint, validate_path, tangent, angle_diff
from .routes import assemble_tail

LENGTHS = {1: (14., 18., 22., 26., 32.), 2: (26., 32., 40.)}
MAX_CURVATURE = .2


def drivable(scene):
    """Mapped lanes, connectors and intersection areas: where the car may physically be."""
    cache = scene.__dict__.get('prepared_drivable_surface')
    if cache is None:
        shapes = [scene.graph.surface, *getattr(scene.graph, 'junction_shapes', [])]
        cache = scene.__dict__['prepared_drivable_surface'] = prep(unary_union(shapes).buffer(.05))
    return cache


def _opposing(scene, xy, h):
    """Any opposing-traffic lane (outside an intersection) under the car body."""
    body = footprint(xy, h, 4.8, 2.0)
    for i in scene.tree.query(body, predicate='intersects'):
        node = scene.nodes[scene.keys[int(i)]]
        if node.kind != 'lane' or not node.polygon.intersects(body):
            continue
        p = node.baseline.interpolate(node.baseline.project(Point(xy)))
        if abs(angle_diff(tangent(node.baseline, p), h)) > math.radians(120):
            return node.key
    return None


def _path(scene, sections):
    points, cuts = [], []
    for key, start, end in sections:
        part = scene.section(key, start, end)
        if points and np.linalg.norm(points[-1]-part[0]) > 1.0:
            raise ValueError('Target path has disconnected map segments')
        cuts.append((key, start, end, float(arc(np.asarray(points))[-1]) if len(points) > 1 else 0.))
        points.extend(part)
    points = clean(points)
    if len(points) < 2:
        raise ValueError('Target path is empty')
    return points, cuts


def _split(scene, cuts, distance):
    """Sections of the path that remain after `distance` along it."""
    rest = []
    for key, start, end, at in cuts:
        length = float(arc(scene.section(key, start, end))[-1])
        if at+length <= distance+1e-6:
            continue
        offset = start+max(0., distance-at)
        rest.append((key, offset, end))
    return rest


def _candidates(scene, lane, action, junction=None):
    """(target lane, lane delta, path sections after the target lane, exit connector)."""
    node = scene.nodes[lane]
    group = sorted(scene.graph.lane_groups.get(node.lane_group, [node]), key=lambda n: n.lane_index or 0)
    found = []
    for other in group:
        delta = (other.lane_index or 0)-(node.lane_index or 0)
        if other.key == lane or abs(delta) > (1 if action.startswith('lane_change') else 2):
            continue
        if action == 'lane_change_left' and delta != -1 or action == 'lane_change_right' and delta != 1:
            continue
        if action.startswith('lane_change'):
            found.append((other.key, delta, None, None))
            continue
        for m in scene.topology.options(other.key, action):
            if m.connector not in scene.graph.native_ids or (action != 'go_straight' and m.road_bend):
                continue
            if junction is not None:
                from .junction_index import junction_of
                if junction_of(scene, m.connector) != junction:
                    continue
            found.append((other.key, delta, m, m.connector))
    return sorted(found, key=lambda c: (abs(c[1]), c[3] or ''))


def _shift(scene, xy, h, delta, line, length):
    """Parallel-to-path quintic shift from the car onto `line` over `length` m."""
    d = np.linspace(0, length, int(length*2)+1)
    base = np.array([line.interpolate(float(x)).coords[0] for x in d])
    t = np.gradient(base, axis=0); t /= np.linalg.norm(t, axis=1)[:, None]
    n = np.column_stack([-t[:, 1], t[:, 0]])
    lateral = float((xy-base[0])@n[0])
    if abs(angle_diff(math.atan2(t[0, 1], t[0, 0]), h)) > math.radians(20):
        raise ValueError('Target path is not parallel to the car')
    # delta > 0 means the target is to the right: the car sits on its left.
    if lateral*np.sign(delta) < 1.5*abs(delta)-.2 or abs(lateral) > 5.5*abs(delta):
        raise ValueError('Target path is not the adjacent lane on that side')
    u = d/length; blend = 10*u**3-15*u**4+6*u**5
    curve = base+n*(lateral*(1-blend))[:, None]
    curve += (xy-curve[0])*(1-blend)[:, None]
    ok, reason = validate_path(curve)
    if not ok:
        raise ValueError(reason)
    headings = np.unwrap(np.arctan2(*np.gradient(curve, axis=0)[:, ::-1].T))
    step = np.linalg.norm(np.diff(curve, axis=0), axis=1)
    if len(step) > 2 and np.max(np.abs(np.diff(headings[1:]))/np.maximum(.25, step[1:])) > MAX_CURVATURE:
        raise ValueError('Merge is too sharp for this length')
    surface = drivable(scene)
    for p, hh in zip(curve[::2], headings[::2]):
        if not surface.covers(footprint(p, hh, 4.8, 2.0)):
            raise ValueError('Vehicle footprint leaves the drivable surface during the merge')
        if _opposing(scene, p, hh):
            raise ValueError('Merge would put the car over an opposing-traffic lane')
    return curve, lateral


def straight_merge(scene, xy, h, lane, target):
    """Merge edge for the task search: onto `target`'s straight path through the junction.

    Returns (curve, end_key, end_offset, proof); the search continues from there.
    """
    node, tnode = scene.nodes[lane], scene.nodes[target]
    delta = (tnode.lane_index or 0)-(node.lane_index or 0)
    if abs(delta) != 1:
        raise ValueError('Merge edges move one lane')
    straight = [m for m in scene.topology.options(target, 'go_straight') if m.connector in scene.graph.native_ids]
    if not straight or scene.topology.forward.get(target, [None])[0] != straight[0].connector:
        raise ValueError('Adjacent lane has no mapped straight path here')
    s0 = float(tnode.baseline.project(Point(xy)))
    points, cuts = _path(scene, scene.continuation(target, s0, limit=200))
    line = LineString(points)
    last = None
    for length in LENGTHS[1]:
        try:
            if line.length < length+15:
                raise ValueError('Target path is too short for the merge')
            curve, lateral = _shift(scene, np.asarray(xy, float), h, delta, line, length)
            rest = _split(scene, cuts, length)
            if not rest:
                raise ValueError('Target path ends during the merge')
            end_key, end_offset, _ = rest[0]
            return curve, end_key, end_offset, dict(kind='merge', entry_lane=lane, target_entry_lane=target,
                source_corridor=lane, target_corridor=target, lane_delta=int(delta), lateral_start_m=round(lateral, 2))
        except ValueError as error:
            last = error
    raise last or ValueError('No merge fits')


def late_merge(scene, state, action, diagnostics=None, junction=None):
    """Return (route, maneuver_start_m, completion_m, source) or None."""
    diagnostics = diagnostics if diagnostics is not None else {}
    rejections = diagnostics.setdefault('merge_rejections', [])
    located = scene.locate(state)
    if not located or scene.nodes[located[0]].kind != 'lane':
        return None
    lane = located[0]
    xy, h = np.asarray(state['xy'], float), float(state['heading'])
    for target, delta, movement, connector in _candidates(scene, lane, action, junction):
        tnode = scene.nodes[target]
        s0 = float(tnode.baseline.project(Point(xy)))
        if movement is not None:
            exit_lane = scene.nodes[movement.target]
            required = [(target, s0, tnode.baseline.length), (connector, 0, scene.nodes[connector].baseline.length),
                        (movement.target, 0, min(8., exit_lane.baseline.length))]
            tail = scene.continuation(movement.target, min(8., exit_lane.baseline.length))
        else:
            required, tail = [], scene.continuation(target, s0)
        try:
            points, cuts = _path(scene, required+tail if movement is None else required+tail[:3])
        except ValueError as error:
            rejections.append(dict(target=target, connector=connector, reason=str(error)))
            continue
        line = LineString(points)
        for length in LENGTHS[abs(delta)]:
            try:
                if line.length < length+(5 if movement is not None else 15):
                    raise ValueError('Target path is too short for the merge')
                curve, lateral = _shift(scene, xy, h, delta, line, length)
                rest = _split(scene, cuts, length)
                if movement is not None and not any(r[0] == connector for r in rest):
                    raise ValueError('Merge would finish after the junction movement itself')
                if movement is not None:
                    keep = [r for r in rest if r[0] in (target, connector, movement.target)]
                    more = rest[len(keep):]
                else:
                    keep, more = rest[:1], rest[1:]
                prefix = curve.tolist()
                merge_end = float(arc(curve)[-1])
                route = assemble_tail(scene, keep, more, None, prefix=prefix)
                route['segments'] = [dict(node_id=lane, start=0., end=merge_end)]+route['segments']
                route['movements'] = scene.topology.describe(route['segments'])
                side = 'lane_change_right' if delta > 0 else 'lane_change_left'
                lanes = abs(delta)
                prep_info = dict(action=side, kind='merge', start=0., end=merge_end, target=target,
                    source_corridor=lane, target_corridor=target, entry_lane=lane, target_entry_lane=target,
                    lane_delta=int(delta), source_rank=scene.nodes[lane].lane_index, target_rank=tnode.lane_index,
                    lateral_start_m=round(lateral, 2))
                label = (f"Change {'right' if delta > 0 else 'left'}: lane {prep_info['source_rank']} to lane {prep_info['target_rank']}"
                         + (' (late merge, map has no link from this lane)' if movement is not None else ' (late merge)'))
                steps = [dict(action=side, start=0., end=merge_end, label=label, source=lane, target=target)]
                if movement is not None:
                    seg = next(s for s in route['segments'] if s['node_id'] == connector)
                    exit_seg = next(s for s in route['segments'] if s['node_id'] == movement.target and s['start'] >= seg['end']-.1)
                    completion, begin = exit_seg['end'], max(0., seg['start'])
                    if begin > merge_end+.5:
                        steps.append(dict(action='keep_lane', start=merge_end, end=begin, label='Follow the mapped lane to the junction'))
                    steps.append(dict(action=action, start=max(merge_end, begin), end=completion, connector=connector,
                        label={'go_straight': 'Go straight through the junction on the mapped path',
                               'turn_left': 'Turn left on the mapped path', 'turn_right': 'Turn right on the mapped path'}[action],
                        source=target, target=movement.target))
                else:
                    completion, begin = merge_end, 0.
                route.update(preparations=[prep_info], authorized_maneuver=connector, task_steps=steps,
                    late_merge=dict(lanes=lanes, length_m=length, target=target, connector=connector),
                    geometry_source='late_merge')
                return route, begin, completion, connector or target
            except (ValueError, StopIteration) as error:
                rejections.append(dict(target=target, connector=connector, length=length, reason=str(error)))
    diagnostics['merge_reason'] = 'No smooth merge into an adjacent mapped path fits here'
    return None

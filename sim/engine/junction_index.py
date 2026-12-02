"""Intersections a passenger can name: "this one", "the next", "the second light" (v48).

nuPlan types every lane connector with its intersection. Types 0 (default),
1 (traffic light) and 2 (stop sign) are real intersections. Types 3-5 (lane
branch, lane merge, pass-through) are where the map joins road segments; they
are not counted, so "the next intersection" means what a passenger sees.
"""
import re
from .topology import RoadTopology  # noqa: F401  (type context only)
from .road_class import driveway_junction

COUNTED = {0, 1, 2}
KIND = {0: 'intersection', 1: 'traffic light', 2: 'stop sign'}
AT_STOP_LINE_M = 15.
HERE_WORDS = {'here', 'right here', 'at this intersection', 'this intersection', '就在这里', '这里', '这个路口'}


def junction_of(scene, key):
    """Intersection id of a connector (None for lanes and road joins outside one)."""
    g = scene.graph
    fid = getattr(g, 'connector_junction', {}).get(key)
    if fid is None and key.startswith('J_'):
        cache = scene.__dict__.setdefault('generated_junction', {})
        if key not in cache:
            mid = scene.nodes[key].baseline.interpolate(.5, normalized=True)
            cache[key] = next((f for f, info in g.junction_info.items()
                               if g.junction_shapes[info['index']].buffer(.5).contains(mid)), None)
        fid = cache[key]
    return fid


def counted(scene, fid, kind='intersection'):
    info = getattr(scene.graph, 'junction_info', {}).get(fid)
    if not info:
        return False
    if kind == 'light':
        return info['type'] == 1
    if kind == 'stop':
        return info['type'] == 2
    return info['type'] in COUNTED


def describe(j):
    if j.get('landmark'):
        return f"{j['landmark']} ({max(0, j['exit_m']):.0f} m ahead)"
    n = j.get('ordinal')
    where = 'this intersection' if j.get('current') else (
        f"the {'next' if n == 1 else _ordinal(n)} {dict(light='light', stop='stop sign').get(j.get('kind_asked'), 'intersection')}")
    return f"{where} ({KIND.get(j['type'], 'intersection')}, {max(0, j['entry_m']):.0f} m ahead)" if not j.get('current') else \
        f"{where} ({KIND.get(j['type'], 'intersection')})"


def _ordinal(n):
    return {1: 'first', 2: 'second', 3: 'third', 4: 'fourth', 5: 'fifth'}.get(n, f'{n}th')


def ahead(scene, state, limit=2000.):
    """Counted intersections along the road ahead, nearest first.

    The road continues straight through each intersection; where the car's own
    lane stops going straight (a turn-only lane), the walk continues on the
    straight exit of a lane beside it, as a driver reading the road would.
    """
    located = scene.locate(state)
    if not located:
        return []
    topo = scene.topology
    out, travelled, key, start, groups = [], 0., located[0], located[1], set()

    def note(k, a, b, d):
        fid = junction_of(scene, k)
        if fid is None or not counted(scene, fid):
            return
        info = scene.graph.junction_info[fid]
        if out and out[-1]['fid'] == fid:
            out[-1]['exit_m'] = d+(b-a)
        else:
            movement = topo.by_connector.get(k)
            out.append(dict(fid=fid, type=info['type'], entry_m=d, exit_m=d+(b-a),
                            minor=bool(movement and driveway_junction(scene, fid, movement.source))))

    while travelled < limit:
        last = None
        for k, a, b in topo.corridor(key, start, limit=limit-travelled):
            if scene.nodes[k].kind == 'connector':
                note(k, a, b, travelled-(a if not out and k == located[0] else 0.))
            travelled += b-a
            last = (k, a, b)
        if last is None:
            break
        k, a, b = last
        node = scene.nodes[k]
        if node.kind != 'lane' or b < node.baseline.length-.05 or node.lane_group in groups:
            break
        groups.add(node.lane_group)
        movements = [m for lane in scene.graph.lane_groups.get(node.lane_group, [node])
                     for m in topo.by_lane.get(lane.key, []) if m.connector in scene.graph.native_ids]
        if not movements:
            break
        # The junction this lane ends at (even if this lane only turns there).
        fid = junction_of(scene, movements[0].connector)
        straight = sorted([m for m in movements if m.action == 'go_straight'], key=lambda m: m.connector)
        length = float(scene.nodes[straight[0].connector].baseline.length) if straight else 0.
        if fid is not None and counted(scene, fid) and not (out and out[-1]['fid'] == fid):
            info = scene.graph.junction_info[fid]
            out.append(dict(fid=fid, type=info['type'], entry_m=travelled, exit_m=travelled+length,
                            minor=driveway_junction(scene, fid, node.key)))
        if not straight:
            break
        travelled += length
        key, start = straight[0].target, 0.
    # "This intersection": the car is inside it, or waiting at its stop line. A moving
    # car approaching one calls it "the next intersection".
    if out and (out[0]['entry_m'] <= 0 or (out[0]['entry_m'] <= AT_STOP_LINE_M and state.get('speed', 0) < .5)):
        out[0]['current'] = True
    return out


NEXT = re.compile(r"\bnext\b|\banother\b|\bfollowing\b|\bsecond\b|\bone after\b|下一|下个")
AFTER = re.compile(r"\b(after|past|pass|passing|beyond|once you('ve)? (passed|cleared|gone through))\b|之后|过了|以后")


def resolve(scene, state, stage):
    """Target intersection for a stage, or None when the stage names none.

    trigger 'intersection' / 'traffic_light' with trigger_value: 0 = this one
    (the car is in it or at its stop line), 1 = the next one after that,
    k = the k-th one ahead. mode 'after' when the wording says after/past.
    """
    trigger = stage.get('trigger')
    constraints = [c.strip().lower() for c in stage.get('constraints') or []]
    here = stage.get('action') == 'u_turn' and any(c in HERE_WORDS for c in constraints)
    if trigger not in ('intersection', 'traffic_light', 'stop_sign') and not here:
        return None
    kind = {'traffic_light': 'light', 'stop_sign': 'stop'}.get(trigger, 'intersection')
    text = (stage.get('trigger_text') or '').lower()
    value = 0 if here else stage.get('trigger_value')
    value = None if value is None else int(value)
    # v49: a driveway mouth on a street is not what a passenger calls "the intersection".
    found = [j for j in ahead(scene, state) if counted(scene, j['fid'], kind) and not (kind == 'intersection' and j.get('minor'))]
    current = found[0] if found and found[0].get('current') else None
    noun = {'light': 'traffic light', 'stop': 'stop sign'}.get(kind, 'intersection')
    counted_next = bool(NEXT.search(text))
    if value is None or value <= 0 or (value == 1 and not counted_next):
        # v49: "this light", "the intersection", "the stop sign up ahead": the nearest one, the one the car is at if it
        # is at one. People say "this light" well before the stop line (doPlan), so approaching is enough.
        if not found:
            raise ValueError(f'No {noun} is mapped ahead on this road')
        target = dict(found[0], ordinal=0 if current else 1)
    else:
        # "the next light" while waiting at one is the one after it; "the second light" counts the ones ahead.
        later = [j for j in found if j is not current]
        if len(later) < value:
            raise ValueError(f'Only {len(later)} more {noun}(s) are mapped ahead on this road')
        target = dict(later[value-1], ordinal=value)
    target['kind_asked'] = kind
    target['mode'] = 'after' if AFTER.search((stage.get('trigger_text') or '').lower()) else 'at'
    return target

"""Ego track -> what the car did on the lane graph: junction movements, lane changes, stops.

Lanes are matched by containment + heading with continuity; the movement through a junction is read from the
entry lane and the exit lane (the connector that links them), not from whichever overlapping connector polygon
happened to contain the car.
"""
import json, math, sys
from collections import Counter
from functools import lru_cache
import numpy as np
from shapely.geometry import Point
from shapely.strtree import STRtree
from common import scene, wrap, EVAL


@lru_cache(maxsize=1)
def index():
    s = scene(); keys = list(s.nodes); polys = [s.nodes[k].polygon for k in keys]
    groups = {}
    for k, n in s.nodes.items():
        if n.kind == 'lane':
            groups.setdefault(str(n.lane_group), []).append(int(n.lane_index))
    return keys, polys, STRtree(polys), {g: (min(v), max(v)) for g, v in groups.items()}


def tangent(key, xy):
    b = scene().nodes[key].baseline; a = b.project(Point(xy))
    p0, p1 = b.interpolate(max(0, a - 1)), b.interpolate(min(b.length, a + 1))
    return math.atan2(p1.y - p0.y, p1.x - p0.x)


def junction(key):
    from engine.junction_index import junction_of
    return junction_of(scene(), key)


def lanes(tr, heading_tolerance=.8, near=1.0):
    """Lane or connector key per frame (None off the mapped lanes)."""
    s = scene(); keys, polys, tree, _ = index(); out = []; prev = None
    for x, y, h in zip(tr['x'], tr['y'], tr['h']):
        p = Point(x, y)
        cands = [keys[i] for i in tree.query(p) if polys[i].contains(p)]
        if not cands:
            cands = [keys[i] for i in tree.query(p.buffer(near)) if polys[i].distance(p) < near]
        cands = [k for k in cands if abs(wrap(tangent(k, (x, y)) - h)) < heading_tolerance]
        if not cands:
            out.append(None); continue
        if prev in cands:
            out.append(prev); continue
        linked = set()
        if prev:
            first = set(s.graph.edges.get(prev, {}))
            linked = first | {k for f in first for k in s.graph.edges.get(f, {})}
        best = min(cands, key=lambda k: (k not in linked, abs(wrap(tangent(k, (x, y)) - h)) + s.nodes[k].baseline.distance(p) * .2))
        out.append(best); prev = best
    return out


def runs(keys):
    out = []
    for i, k in enumerate(keys):
        if out and out[-1][0] == k: out[-1][2] = i
        else: out.append([k, i, i])
    return out


def lane_info(key):
    n = scene().nodes[key]; lo, hi = index()[3][str(n.lane_group)]
    return dict(lane=key, group=str(n.lane_group), from_left=int(n.lane_index) - lo, from_right=hi - int(n.lane_index), lanes=hi - lo + 1)


def events(tr, i0=0, i1=None):
    """Time-ordered events in frames [i0, i1]."""
    from engine.topology import direction
    s = scene(); topo = s.topology; g = s.graph
    i1 = len(tr['x']) - 1 if i1 is None else min(i1, len(tr['x']) - 1)
    keys = tr.get('_lanes') or lanes(tr); tr['_lanes'] = keys
    seg = [[k, a, b] for k, a, b in runs(keys[i0:i1 + 1])]
    for r in seg: r[1] += i0; r[2] += i0
    kind = lambda k: None if k is None else s.nodes[k].kind
    ev = []
    # stops
    v = np.asarray(tr['v'][i0:i1 + 1]); t = tr['t']
    j = 0
    while j < len(v):
        if v[j] < .3:
            e = j
            while e + 1 < len(v) and v[e + 1] < .3: e += 1
            if t[i0 + e] - t[i0 + j] >= 2.:
                ev.append(dict(type='stop', i=i0 + j, i_end=i0 + e, seconds=round(t[i0 + e] - t[i0 + j], 1), key=keys[i0 + j]))
            j = e + 1
        else: j += 1
    # lane changes between consecutive lane runs, junction passages between lanes
    n = 0
    while n < len(seg):
        k, a, b = seg[n]
        if kind(k) == 'lane':
            nxt = seg[n + 1] if n + 1 < len(seg) else None
            if nxt and kind(nxt[0]) == 'lane':
                rel = g.edges.get(k, {}).get(nxt[0])
                if rel in ('left', 'right'):
                    ev.append(dict(type='lane_change', direction=rel, i=nxt[1], source=k, target=nxt[0]))
                else:
                    A, B = s.nodes[k], s.nodes[nxt[0]]
                    if str(A.lane_group) == str(B.lane_group) and A.lane_index != B.lane_index:
                        ev.append(dict(type='lane_change', direction='left' if B.lane_index < A.lane_index else 'right', i=nxt[1],
                                       source=k, target=nxt[0], lanes=abs(int(B.lane_index) - int(A.lane_index))))
            n += 1; continue
        # a run of connectors / off-map frames
        m = n
        while m < len(seg) and kind(seg[m][0]) != 'lane': m += 1
        entry = seg[n - 1][0] if n > 0 else None
        exit_ = seg[m][0] if m < len(seg) else None
        conns = [x for x in seg[n:m] if x[0] is not None]
        if not conns:
            if seg[m - 1][2] - seg[n][1] >= 5:
                ev.append(dict(type='offmap', i=seg[n][1], i_end=seg[m - 1][2]))
            n = m; continue
        if any(x[0] is None and x[2] - x[1] >= 10 for x in seg[n:m]):
            ev.append(dict(type='offmap', i=seg[n][1], i_end=seg[m - 1][2], inside_passage=True))
        # split the passage where the intersection id changes
        parts = []
        for x in conns:
            f = junction(x[0])
            if parts and parts[-1]['fid'] == f: parts[-1]['i_end'] = x[2]; parts[-1]['connectors'].append(x[0])
            else: parts.append(dict(fid=f, i=x[1], i_end=x[2], connectors=[x[0]]))
        for q, part in enumerate(parts):
            src = entry if q == 0 else None; dst = exit_ if q == len(parts) - 1 else None
            # A drive that starts or ends inside the intersection: the connector's own lanes stand in for the missing side.
            first, last = topo.by_connector.get(part['connectors'][0]), topo.by_connector.get(part['connectors'][-1])
            inferred = False
            if src is None and first is not None: src = first.source; inferred = True
            if dst is None and last is not None: dst = last.target; inferred = True
            mv = None; how = 'connector'
            if src and dst:
                mv = next((x for x in topo.by_lane.get(src, []) if x.target == dst and junction(x.connector) == part['fid']), None) or \
                     next((x for x in topo.by_lane.get(src, []) if x.target == dst), None)
                how = 'entry_exit'
                if mv is None:
                    A, B = s.nodes[src], s.nodes[dst]
                    same = [x for lane in g.lane_groups.get(A.lane_group, []) for x in topo.by_lane.get(lane.key, [])
                            if str(s.nodes[x.target].lane_group) == str(B.lane_group)]
                    if same:
                        mv = min(same, key=lambda x: abs(int(s.nodes[x.source].lane_index) - int(A.lane_index)) + abs(int(s.nodes[x.target].lane_index) - int(B.lane_index)))
                        how = 'group'
            if mv is None:
                c = Counter(part['connectors']).most_common(1)[0][0]
                mv = topo.by_connector.get(c); how = 'connector'
            if mv is None or how == 'connector' and (src is None or dst is None):
                # geometric fallback over the passage
                turn = wrap(tr['h'][part['i_end']] - tr['h'][part['i']])
                action = mv.action if mv is not None and abs(turn) < .5 and mv.action == 'go_straight' else direction(turn); bend = False
                how = 'heading'
            else:
                action, bend = mv.action, bool(mv.road_bend)
            info = g.junction_info.get(part['fid']) if part['fid'] is not None else None
            ev.append(dict(type='junction', fid=part['fid'], jtype=info['type'] if info else None,
                           counted=bool(info and info['type'] in (0, 1, 2)), action=action, road_bend=bend, how=how,
                           i=part['i'], i_end=part['i_end'], source=src, target=dst, inferred_ends=inferred,
                           connector=mv.connector if mv is not None else part['connectors'][0]))
            if how == 'group' and mv is not None:
                A, B = s.nodes[src], s.nodes[dst]
                shift = (int(B.lane_index) - int(s.nodes[mv.target].lane_index)) - (int(A.lane_index) - int(s.nodes[mv.source].lane_index))
                if shift:
                    ev.append(dict(type='lane_change', direction='right' if shift > 0 else 'left', i=part['i_end'], source=src, target=dst,
                                   lanes=abs(shift), in_junction=True))
        n = m
    ev.sort(key=lambda e: (e['i'], e['type'] != 'stop'))
    return ev


def load(clip):
    return json.loads((EVAL / f'results/tracks/{clip}.json').read_text())


if __name__ == '__main__':
    clip = sys.argv[1]; tr = load(clip)
    i0 = int(sys.argv[2]) if len(sys.argv) > 2 else 0; i1 = int(sys.argv[3]) if len(sys.argv) > 3 else None
    keys = lanes(tr); tr['_lanes'] = keys
    print('frames', len(keys), 'off-map', sum(k is None for k in keys))
    for e in events(tr, i0, i1):
        extra = {k: v for k, v in e.items() if k not in ('type', 'i', 'i_end')}
        print(f"{e['i']:5d} t={tr['t'][e['i']]:6.1f}s {e['type']:11s}", json.dumps(extra)[:230])

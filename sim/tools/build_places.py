"""Build engine/places-las-vegas.json: named places next to mapped lanes (v50).

Source: an OpenStreetMap extract in <data root>/data/osm (ODbL; fetched with the three Overpass queries in tools/osm,
see docs/DATA.md) + the nuPlan Las Vegas lane map. Neither input is part of this repository; the json it writes is.
The nuPlan map has no place names. This joins the two once, offline, so the engine only reads a small file:

  name, other names, kind            from OSM tags
  center, outline (UTM 32611)        to tell which of several same-named places is nearest, and when the car passes one
  arrivals [{lane, offset, mph, gap_m}]  where a ride to this place may end. Lanes of 15 mph and less within 150 m of
                                     the outline are driveways and drop-off lanes; of those, the slowest class present
                                     (5 mph drop-off lanes first, then 10, then 15) within 15 m of that class's nearest
                                     lane, plus any slow lane within 30 m of the outline. With no slow lane in reach,
                                     the nearest street lanes. First in the list = slowest class, nearest. Only lanes a
                                     route can reach from the main road network, and never one with a street (25 mph
                                     or more) between it and the place; each at the point closest to the place.
                                     The route search ends at whichever of them is the shortest drive.

The arrival rule was checked against the real pick-up/drop-off stops in the 11 local nuPlan logs
(evaluation/doplan/REPORT.md, "How good are the place answers").

usage: ECE191_DATA_ROOT=... python sim/tools/build_places.py      (writes the json and prints a summary)
Run sim/tools/build_not_slips.py afterwards.
"""
import json, math, os, pickle, sys
from pathlib import Path
import numpy as np
from pyproj import Transformer
from shapely.geometry import Point, Polygon, LineString
from shapely.ops import unary_union
from shapely.strtree import STRtree

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from engine.runtime_paths import ROOT, scene_metadata
from engine.road_class import speeds
from engine.topology import RoadTopology
import engine.scene as S

REACH_M = 150.        # a place farther than this from every routable lane is left out
NEXT_TO_M = 30.       # any slow lane this close to the outline is an arrival lane too
MIN_LANE_M = 8.       # map stubs shorter than this are not places to stop
MAX_ARRIVALS = 12
STREET_MPS = 11.0     # 25 mph and up is a street (engine/road_class.py)
OUT = HERE / 'engine/places-las-vegas.json'


def scene1():
    path = HERE / 'tests/results/scene1-safe.pkl'
    if path.exists():
        s = pickle.loads(path.read_bytes()); s.topology = RoadTopology(s.graph); s.forward = s.topology.forward
        return s
    return S.get_scene(1, 'safe')


def frame():
    meta = scene_metadata(1)
    init = [*meta['start_pose']['xy'], 0., 0., 0., 0., meta['start_pose']['heading']]      # as the engine reads it: x, y, ..., heading
    return np.asarray(meta['origin_xy_m'], float), meta['source_epsg'], init


ORIGIN, EPSG, INIT = frame()
TF = Transformer.from_crs(4326, EPSG, always_xy=True)
C, SN = math.cos(INIT[6]), math.sin(INIT[6])


def utm(lon, lat):
    x, y = TF.transform(lon, lat)
    return float(x), float(y)


def local(p):
    x, y = p[0] - ORIGIN[0], p[1] - ORIGIN[1]
    return C * x + SN * y - C * INIT[0] - SN * INIT[1], -SN * x + C * y + SN * INIT[0] - C * INIT[1]


def shape(e):
    """UTM geometry of an OSM element (Polygon for closed ways and multipolygons, Point for nodes)."""
    if e['type'] == 'node':
        return Point(utm(e['lon'], e['lat']))
    if e['type'] == 'way':
        c = [utm(p['lon'], p['lat']) for p in e.get('geometry', [])]
        if len(c) > 3 and c[0] == c[-1]:
            return Polygon(c).buffer(0)
        return LineString(c).buffer(1.) if len(c) > 1 else None
    lines, polys = [], []
    for m in e.get('members', []):
        if m['type'] == 'way' and m.get('role') in ('outer', 'outline', 'part', 'perimeter', '') and m.get('geometry'):
            c = [utm(p['lon'], p['lat']) for p in m['geometry']]
            if len(c) > 3 and c[0] == c[-1]:
                polys.append(Polygon(c).buffer(0))
            elif len(c) > 1:
                lines.append(LineString(c))
    if lines:       # an outer ring drawn as several ways
        from shapely.ops import polygonize
        polys += [q.buffer(0) for q in polygonize(unary_union(lines))] or [l.buffer(1.) for l in lines]
    return unary_union(polys) if polys else None


def kind_of(t):
    if t.get('tourism') in ('hotel', 'motel', 'hostel', 'guest_house'): return 'hotel'
    if t.get('amenity') == 'casino': return 'casino'
    if t.get('shop') in ('mall', 'department_store'): return 'mall'
    if t.get('amenity') == 'parking': return 'parking'
    if t.get('amenity') == 'fuel': return 'gas station'
    if t.get('tourism') in ('museum', 'gallery'): return 'museum'
    if t.get('tourism') in ('attraction', 'theme_park', 'viewpoint', 'artwork', 'zoo', 'aquarium'): return 'attraction'
    if t.get('amenity') in ('restaurant', 'cafe', 'fast_food', 'bar', 'pub', 'ice_cream', 'food_court', 'nightclub'): return 'food'
    if t.get('amenity') in ('theatre', 'cinema', 'arts_centre', 'events_venue', 'conference_centre', 'exhibition_centre'): return 'venue'
    if t.get('leisure') in ('stadium', 'sports_centre', 'arena'): return 'venue'
    if t.get('amenity') in ('hospital', 'clinic', 'pharmacy'): return 'medical'
    if t.get('leisure') in ('park', 'garden'): return 'park'
    if t.get('railway') == 'station' or t.get('public_transport') == 'station': return 'station'
    if t.get('shop'): return 'shop'
    if t.get('office'): return 'office'
    return 'place'


def routable(s):
    """Lanes a route can end on: reachable from the main road network, and (second set) also able to return to it.

    Uses the same edges as the route search (lane corridors, adjacent lanes, turns, branches). About one lane in six
    has no way in at all on this map: the first lane out of a garage or of an unmapped driveway.
    """
    from engine.safe_task import _detour_costs
    _detour_costs(s, set(), set(), 150., branches=True)
    incoming = s.__dict__['destination_incoming_cost']
    out, inn = {}, {}
    for target, sources in incoming.items():
        for source, *_ in sources:
            out.setdefault(source, set()).add(target); inn.setdefault(target, set()).add(source)
    order, seen = [], set()
    for root in s.nodes:                      # Kosaraju, iterative
        if root in seen:
            continue
        seen.add(root); stack = [(root, iter(out.get(root, ())))]
        while stack:
            node, it = stack[-1]
            nxt = next((n for n in it if n not in seen), None)
            if nxt is None:
                order.append(node); stack.pop()
            else:
                seen.add(nxt); stack.append((nxt, iter(out.get(nxt, ()))))
    label, parts = {}, []
    for root in reversed(order):
        if root in label:
            continue
        part, stack = [root], [root]; label[root] = len(parts)
        while stack:
            for n in inn.get(stack.pop(), ()):
                if n not in label:
                    label[n] = len(parts); part.append(n); stack.append(n)
        parts.append(part)
    main = set(max(parts, key=len))
    def spread(start, edges):
        reached, stack = set(start), list(start)
        while stack:
            for n in edges.get(stack.pop(), ()):
                if n not in reached:
                    reached.add(n); stack.append(n)
        return reached
    down = spread(main, out)
    return down, down & spread(main, inn), len(main)


def main():
    s, limit = scene1(), speeds()
    down, both, main_size = routable(s)
    lanes = [k for k, n in s.nodes.items() if n.kind == 'lane' and k in limit and k in down]
    print('lanes', sum(1 for n in s.nodes.values() if n.kind == 'lane'), 'reachable from the main network', len(lanes),
          'of which can also return to it', sum(1 for k in lanes if k in both), '(main network nodes: %d)' % main_size)
    lines = [s.nodes[k].baseline for k in lanes]
    tree = STRtree(lines)
    elements, seen = [], set()
    for name in ('las-vegas-strip-pois-relations.json', 'las-vegas-strip-pois-geom.json', 'las-vegas-strip-pois.json'):
        for e in json.loads((ROOT / 'data/osm' / name).read_text(encoding='utf-8'))['elements']:
            key = (e['type'], e['id'])
            if key in seen or not e.get('tags', {}).get('name'):
                continue
            if (name.endswith('geom.json') and e['type'] != 'way') or (name.endswith('pois.json') and e['type'] != 'node'):
                continue   # relations come with member geometry from the first file, ways with geometry from the second
            seen.add(key); elements.append(e)
    # A lane on the far side of a street is not at the place: the forecourt of the resort across the boulevard is
    # within 150 m of this one's outline too. Nothing of 25 mph or more may lie between the lane and the place.
    from shapely.ops import nearest_points
    streets = [k for k, n in s.nodes.items() if n.kind == 'lane' and limit.get(k, 0.) >= STREET_MPS]
    fast = set(streets)
    # ... and the connectors that carry a street through an intersection (connectors have no speed limit of their own)
    streets += [k for k, n in s.nodes.items() if n.kind == 'connector' and k in s.graph.native_ids
                and (any(t in fast for t in s.edges.get(k, {})) or any(k in s.edges.get(f, {}) for f in fast))]
    street_tree = STRtree([s.nodes[k].polygon for k in streets])
    def across_street(lane, line, shape):
        a, b = nearest_points(line, shape)
        if a.distance(b) < 1.:
            return False
        between = LineString([a, b])
        return any(streets[int(i)] != lane for i in street_tree.query(between, predicate='intersects'))
    places, skipped = [], dict(no_shape=0, too_big=0, no_lane=0)
    for e in elements:
        t = e['tags']; g = shape(e)
        if g is None or g.is_empty:
            skipped['no_shape'] += 1; continue
        if g.area > 1.5e6:      # "Las Vegas Strip" as one attraction polygon, golf courses spanning the map
            skipped['too_big'] += 1; continue
        gl = Polygon([local(p) for p in g.exterior.coords]) if g.geom_type == 'Polygon' else (
            Point(local(g.coords[0])) if g.geom_type == 'Point' else unary_union([Polygon([local(p) for p in q.exterior.coords]) for q in getattr(g, 'geoms', []) if q.geom_type == 'Polygon']))
        if gl.is_empty:
            skipped['no_shape'] += 1; continue
        near = []
        for i in tree.query(gl.buffer(REACH_M), predicate='intersects'):
            k = lanes[int(i)]; line = lines[int(i)]; d = float(line.distance(gl))
            if d <= REACH_M and line.length >= MIN_LANE_M and not across_street(k, line, gl):
                mph = round(limit[k] * 2.23694)
                near.append(dict(lane=k, mph=mph, gap=d, cls=0 if mph <= 5 else 1 if mph <= 10 else 2 if mph <= 15 else 3,
                                 loop=k in both, length=float(line.length)))
        if not near:
            skipped['no_lane'] += 1; continue
        pool = [c for c in near if c['cls'] <= 2] or near          # slow lanes if there are any, else the street
        best = min(pool, key=lambda c: (c['cls'], not c['loop'], round(c['gap'], 1), -round(c['length'])))
        same = [c for c in pool if c['cls'] == best['cls']]
        chosen = [c for c in same if c['gap'] <= max(NEXT_TO_M, min(x['gap'] for x in same) + 15.)]
        chosen += [c for c in pool if c['gap'] <= NEXT_TO_M and c not in chosen]
        chosen.sort(key=lambda c: (c is not best, c['cls'], round(c['gap'], 1), c['lane']))
        from shapely.ops import nearest_points
        arrivals = []
        for c in chosen[:MAX_ARRIVALS]:
            line = s.nodes[c['lane']].baseline
            target = gl if gl.geom_type == 'Point' else gl.boundary if line.distance(gl) > 0 else gl.centroid
            offset = float(line.project(nearest_points(line, target)[0]))
            margin = min(6., line.length / 2)
            arrivals.append(dict(lane=c['lane'], offset=round(min(max(offset, margin), line.length - margin), 1), mph=c['mph'], gap_m=round(c['gap'])))
        center = g.centroid if g.geom_type != 'Point' else g
        outline = None
        if g.geom_type == 'Polygon':
            outline = [[round(x, 1), round(y, 1)] for x, y in g.simplify(4.).exterior.coords]
        elif g.geom_type == 'MultiPolygon':
            outline = [[round(x, 1), round(y, 1)] for x, y in g.convex_hull.simplify(4.).exterior.coords]
        others = sorted({t[k] for k in ('alt_name', 'old_name', 'short_name', 'official_name', 'name:en', 'loc_name') if t.get(k)} - {t['name']})
        others = [x for o in others for x in o.split(';')]
        places.append(dict(id=f"{e['type']}/{e['id']}", name=t['name'], other_names=others, kind=kind_of(t),
                           center=[round(center.x, 1), round(center.y, 1)], outline=outline, area_m2=round(g.area),
                           arrivals=arrivals))
    places.sort(key=lambda p: (p['name'].lower(), p['id']))
    OUT.write_text(json.dumps(dict(source='OpenStreetMap contributors (ODbL), extract of 2026-11-19; joined with the nuPlan us-nv-las-vegas-strip lane map',
                                   epsg=EPSG, reach_m=REACH_M, places=places), ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    import collections
    print('places', len(places), 'skipped', skipped, 'bytes', OUT.stat().st_size)
    print('kinds', dict(collections.Counter(p['kind'] for p in places).most_common()))
    print('first arrival lane class (mph)', dict(sorted(collections.Counter(p['arrivals'][0]['mph'] for p in places).items())),
          '| arrival lanes per place', dict(sorted(collections.Counter(len(p['arrivals']) for p in places).items())))


if __name__ == '__main__':
    main()

"""Street or driveway?  Lane speed limits from the nuPlan map (v49).

nuPlan marks every hotel entrance and car-park mouth as an intersection. A passenger who says "the intersection"
does not mean those. The map's speed limits tell them apart: streets are 25 mph and up, driveways 15 mph and below.
If the map file cannot be read, nothing is treated as a driveway.
"""
import sqlite3
from functools import lru_cache
from .runtime_paths import map_file

MAP = map_file()
STREET_MPS = 11.0
DRIVEWAY_MPS = 6.8


@lru_cache(maxsize=1)
def speeds():
    try:
        db = sqlite3.connect(MAP.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
        return {f"L{int(fid)}": float(mps) for fid, mps in db.execute("select lane_fid, speed_limit_mps from lanes_polygons") if mps is not None}
    except Exception:
        return {}


def driveway_junction(scene, fid, approach_lane):
    """From this approach on a street, every turn here leads onto a driveway (or there is no turn at all)."""
    from .junction_index import junction_of
    limit = speeds()
    here = limit.get(approach_lane)
    info = scene.graph.junction_info.get(fid)
    if here is None or here < STREET_MPS or not info or info['type'] != 0:
        return False
    group = scene.graph.lane_groups.get(scene.nodes[approach_lane].lane_group, [])
    turns = [m for lane in group for m in scene.topology.by_lane.get(lane.key, [])
             if m.action != 'go_straight' and not m.road_bend and junction_of(scene, m.connector) == fid]
    return all(limit.get(m.target, 99.) <= DRIVEWAY_MPS for m in turns)

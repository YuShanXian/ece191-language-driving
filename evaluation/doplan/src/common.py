"""Shared setup: the engine of this repository (sim/engine), Scene 1's frame, and paths (see paths.py).

Scene 1's local frame covers the whole Las Vegas map, so every clip is evaluated in it.
"""
import json, math, os, pickle, sys
from functools import lru_cache
from pathlib import Path
import numpy as np
from paths import HERE, REPO, SIM, ROOT, EVAL, DOPLAN, DB_DIR  # noqa: F401
sys.path.insert(0, str(SIM))
REAR_AXLE_TO_CENTER = 1.461  # nuPlan Pacifica
# The driven set is G unless the environment names another (set G2: EVAL_SETS=data/sets-g2.json EVAL_SET=G2 DB_DIR=data/nuplan/db-g2).
SETS_FILE = Path(os.environ.get('EVAL_SETS') or 'data/sets.json')
SET_NAME = os.environ.get('EVAL_SET') or 'G'
if not SETS_FILE.is_absolute(): SETS_FILE = EVAL / SETS_FILE
(EVAL / 'results/parses').mkdir(parents=True, exist_ok=True)


def eval_set():
    """The instructions of the driven set (G by default)."""
    return json.loads(SETS_FILE.read_text(encoding='utf-8'))[SET_NAME]


@lru_cache(maxsize=1)
def scene():
    from engine.topology import RoadTopology
    import engine.scene as S, engine.planner as planner
    path = SIM / 'tests/results/scene1-safe.pkl'      # the tests' cache of the map read, when it has been built
    if path.exists():
        s = pickle.loads(path.read_bytes()); s.topology = RoadTopology(s.graph); s.forward = s.topology.forward
    else:
        s = S.get_scene(1, 'safe')
    S.get_scene = planner.get_scene = lambda number, mode='safe': s
    return s


@lru_cache(maxsize=1)
def frame():
    """(origin_xy, epsg, x0, y0, cos, sin, heading) of Scene 1's local frame."""
    from engine.runtime_paths import scene_metadata
    meta = scene_metadata(1)
    (x0, y0), h = meta['start_pose']['xy'], meta['start_pose']['heading']
    return np.asarray(meta['origin_xy_m'], float), meta['source_epsg'], x0, y0, math.cos(h), math.sin(h), h


def to_local(x, y, yaw=None):
    """Map (EPSG) coordinates, optionally with a map yaw, to Scene 1's frame."""
    o, _, x0, y0, c, s, h = frame()
    x = np.asarray(x, float) - o[0]; y = np.asarray(y, float) - o[1]
    lx, ly = c * x + s * y - c * x0 - s * y0, -s * x + c * y + s * x0 - c * y0
    if yaw is None:
        return lx, ly
    return lx, ly, (np.asarray(yaw, float) - h + math.pi) % (2 * math.pi) - math.pi


def wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi

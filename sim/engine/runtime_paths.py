"""Portable runtime paths: repository root, external data root, scene metadata and the nuPlan map file.

The engine reads nothing from a fixed absolute location. ECE191_DATA_ROOT and ECE191_SCENES_ROOT resolve from the
repository root; ECE191_MAP_PATH resolves from the data root. Defaults and the full list are in sim/README.md.
"""
from functools import lru_cache
from pathlib import Path
import json, os

REPO_ROOT = Path(__file__).resolve().parents[2]
ROOT = (REPO_ROOT / os.environ.get("ECE191_DATA_ROOT", ".")).resolve()
DEFAULT_MAP = "data/nuplan/maps/us-nv-las-vegas-strip/9.15.1915/map.gpkg"


def map_file(map_path=None):
    """The nuPlan map: ECE191_MAP_PATH if set, else the scene's own map_path, else the default location."""
    p = Path(os.environ.get("ECE191_MAP_PATH") or map_path or DEFAULT_MAP)
    return p if p.is_absolute() else ROOT / p


@lru_cache(maxsize=16)
def scene_metadata(number):
    """Origin, projection, start pose and map path of one scene (sim/data/scenes/sceneNN.json)."""
    scenes_root = REPO_ROOT / os.environ.get("ECE191_SCENES_ROOT", "sim/data/scenes")
    return json.loads((scenes_root / f"scene{number:02d}.json").read_text(encoding="utf-8"))

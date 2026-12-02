"""Build one scene from the map and keep it for the tests: tests/results/sceneN-safe.pkl (not committed).

    python tests/build_scene_cache.py N        (N = 1..7; run-gates.cjs calls it for every missing scene)
"""
import sys,pickle
from pathlib import Path
root=Path(__file__).parents[1];sys.path.insert(0,str(root))
from engine.scene import get_scene
out=root/'tests/results';out.mkdir(parents=True,exist_ok=True)
n=int(sys.argv[1]);s=get_scene(n,'safe');(out / f'scene{n}-safe.pkl').write_bytes(pickle.dumps(s,protocol=4));print(n,len(s.graph.junction_shapes),flush=True)

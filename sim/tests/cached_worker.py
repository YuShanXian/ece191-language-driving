"""Only cache fresh v41 map reads; rebuild topology for every test process."""
import sys,pickle,runpy
from functools import lru_cache
from pathlib import Path
root=Path(__file__).parents[1]
sys.path.insert(0,str(root))
import engine.scene as scene
import engine.planner as planner
from engine.topology import RoadTopology
original=scene.get_scene
@lru_cache(maxsize=14)
def load(number,mode='safe'):
    path=root/'tests/results' / f'scene{number}-{mode}.pkl'
    if not path.exists():return original(number,mode)
    result=pickle.loads(path.read_bytes())
    result.topology=RoadTopology(result.graph)
    result.forward=result.topology.forward
    return result
scene.get_scene=planner.get_scene=load
runpy.run_path(str(root / 'worker.py'),run_name='__main__')

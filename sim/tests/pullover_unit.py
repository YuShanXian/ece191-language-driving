"""v48: a pull-over never ends inside an intersection (default example 1 from Scene 01)."""
import json,sys
from pathlib import Path
root=Path(__file__).parents[1];sys.path.insert(0,str(root))
from shapely.geometry import Point
from engine.planner import plan,stage
from engine.scene import get_scene
from engine.junction_index import junction_of
scene=get_scene(1,'safe')
def inside(xy):
    return [k for k,n in scene.graph.nodes.items() if n.polygon.contains(Point(xy)) and junction_of(scene,k) is not None]
cases=[]
st=stage('pull_over');st['stop_at_end']=True
# Rightmost lane at 48.8 km/h, 37 m before an intersection: braking in lane would end inside it.
state={'xy':[14.932188430770323,-154.69777664909375],'heading':-1.6102074544053582,'node_id':'L68087','speed':13.555555555555554,'target_speed_mps':13.555555555555554}
r=plan({'scene':1,'mode':'safe','state':state,'stage':st})
end=r['route']['points'][-1] if r.get('route') else None
cases.append(dict(name='pull over at speed before an intersection stops past it',passed=r['status']=='ready' and end is not None and not inside(end),
                  status=r['status'],end=end,reason=r.get('reason')))
# Slow, mid-block: the stop stays where braking puts it.
slow={**state,'speed':2.0}
r=plan({'scene':1,'mode':'safe','state':slow,'stage':st})
cases.append(dict(name='slow pull over mid-block is unchanged',passed=r['status']=='ready' and 'moved' not in (r.get('reason') or '') and r['route']['length']<10,
                  status=r['status'],length=r.get('route',{}).get('length'),reason=r.get('reason')))
(root/'tests/results/pullover-unit.json').write_text(json.dumps(cases,indent=2))
print(json.dumps(cases))
sys.exit(0 if all(c['passed'] for c in cases) else 1)

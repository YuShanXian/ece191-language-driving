"""v49 named intersections as passengers say them (poses taken from doPlan clips).

- "this light" while approaching it is that light (v48 refused: "the car is not at a traffic light right now")
- "the intersection" on a street skips a driveway mouth
- "stop at the light" drives to the stop line and stops; "stop at the stop sign, then turn left" turns at that sign
    python tests/junction_language_unit.py   -> tests/results/junction-language-unit.json
"""
import json, os, pickle, sys
from pathlib import Path
root = Path(__file__).parents[1]; sys.path.insert(0, str(root))
import engine.scene as S, engine.planner as P
from engine.topology import RoadTopology
from engine.junction_index import resolve, ahead
from engine.road_class import speeds
cache = root / 'tests/results/scene1-safe.pkl'
if cache.exists():
    scene = pickle.loads(cache.read_bytes()); scene.topology = RoadTopology(scene.graph); scene.forward = scene.topology.forward
    S.get_scene = P.get_scene = lambda number, mode='safe': scene
else:
    scene = S.get_scene(1, 'safe')

approaching_light = dict(xy=[711.718, 3319.714], heading=2.776, speed=6.012, node_id='C69608', target_speed_mps=5.32)
street_before_driveway = dict(xy=[30.564, 241.951], heading=-1.6299, speed=12.691, node_id='L68024', target_speed_mps=7.37)
strip = dict(xy=[576.4799398938118, 3221.2370774935666], heading=-2.112183393907158, speed=0, node_id='L63094', target_speed_mps=8)

def st(action, trigger='now', value=None, text='', **kw):
    s = P.stage(action); s.update(trigger=trigger, trigger_value=value, trigger_text=text, **kw); return s
def plan(state, stage):
    return P.plan(dict(scene=1, mode='safe', state=state, stage=stage))

cases = []
def case(name, passed, **detail):
    cases.append(dict(name=name, passed=bool(passed), **detail))

case('map speed limits are readable (street/driveway rule active)', len(speeds()) > 1000, lanes=len(speeds()))
lights = [j for j in ahead(scene, approaching_light) if j['type'] == 1]
t = resolve(scene, approaching_light, st('turn_left', 'traffic_light', 0, 'at this light'))
case('"this light" while approaching is the light ahead', t['fid'] == lights[0]['fid'] and t['entry_m'] > 15, entry_m=round(t['entry_m'], 1))
r = plan(approaching_light, st('turn_left', 'traffic_light', 0, 'at this light'))
case('"turn left at this light" while approaching is planned, not refused', r['status'] == 'ready', status=r['status'], reason=(r.get('reason') or '')[:160])
road = ahead(scene, street_before_driveway)
t = resolve(scene, street_before_driveway, st('turn_right', 'intersection', None, 'at the intersection'))
case('"the intersection" skips the driveway mouth', road[0].get('minor') and t['fid'] != road[0]['fid'] and not t.get('minor'),
     first=road[0]['fid'], chosen=t['fid'])
t = resolve(scene, street_before_driveway, st('turn_right', 'traffic_light', None, 'at the light'))
case('"the light" is the first traffic light, driveway or not', t['type'] == 1)
r = plan(strip, st('stop', 'traffic_light', None, 'for the red traffic light', target_text='red traffic light', constraints=['red traffic light']))
light = next(j for j in ahead(scene, strip) if j['type'] == 1)
case('"stop for the red light" stops 3.4 m before the junction', r['status'] == 'ready' and r.get('stop_at_end') and abs(r['route']['length'] - (light['entry_m'] - 3.4)) < .2,
     status=r['status'], length=r.get('route', {}).get('length') if r.get('route') else None, entry_m=round(light['entry_m'], 1))
r = plan(strip, st('stop', 'traffic_light', 2, 'after the second light'))
case('"stop after the second light" stops past its exit', r['status'] == 'ready' and r['route']['length'] > [j for j in ahead(scene, strip) if j['type'] == 1][1]['exit_m'])
r1 = plan(strip, st('stop', 'traffic_light', None, 'at the light'))
end = r1['route']['points'][-1]
stopped = dict(xy=end, heading=strip['heading'], speed=0, node_id=r1['route']['segments'][-1]['node_id'], target_speed_mps=8)
t = resolve(scene, stopped, st('turn_left', 'traffic_light', None, 'at the light'))
case('stopped at the line, "the light" is this light', t['fid'] == light['fid'] and t.get('current'))
t = resolve(scene, stopped, st('turn_left', 'traffic_light', 1, 'at the next light'))
case('stopped at the line, "the next light" is the one after it', t['fid'] != light['fid'])
r = plan(stopped, st('stop', 'traffic_light', None, 'at the light'))
case('already stopped at the light: nothing more to drive', r['status'] == 'control', status=r['status'])
r = plan(strip, st('pull_over', target_text='the Goodwill'))
case('a place the map does not know is held with that reason', r['status'] == 'unsupported' and 'the Goodwill' in r['reason'], reason=r['reason'][:120])
r = plan(strip, st('turn_left', 'traffic_light', None, 'when the light turns green', constraints=['yield to oncoming vehicles']))
case('conditions on signals and other road users are noted, not blocking', r['status'] == 'ready' and len(r.get('notes') or []) == 2 and 'Assumed' in r['reason'],
     notes=r.get('notes'))
(root / 'tests/results/junction-language-unit.json').write_text(json.dumps(cases, indent=1))
for c in cases:
    if not c['passed']: print('FAIL', json.dumps(c)[:400])
print(sum(c['passed'] for c in cases), '/', len(cases))
sys.exit(0 if all(c['passed'] for c in cases) else 1)
